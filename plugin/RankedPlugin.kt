package ranked

import net.rwhps.server.game.event.EventManage
import net.rwhps.server.game.event.core.EventListenerHost
import net.rwhps.server.game.event.game.ServerGameOverEvent
import net.rwhps.server.game.event.game.ServerGameStartEvent
import net.rwhps.server.game.event.game.PlayerJoinEvent
import net.rwhps.server.game.event.game.PlayerLeaveEvent
import net.rwhps.server.game.event.game.ServerHessStartPort
import net.rwhps.server.game.manage.HeadlessModuleManage
import net.rwhps.server.game.player.PlayerHess
import net.rwhps.server.plugin.Plugin
import net.rwhps.server.util.annotations.core.EventListenerHandler
import net.rwhps.server.util.game.command.CommandHandler
import java.net.HttpURLConnection
import java.net.URL
import kotlin.concurrent.thread

/**
 * Draft RW-HPS plugin. Compile it against the exact RW-HPS version deployed
 * on the host; it has not been compiled in the preparation workspace.
 *
 * Environment:
 *   RANKED_API_URL   default http://127.0.0.1:8765
 *   RANKED_API_TOKEN same token as app.py
 */
class RankedPlugin : Plugin() {
    private data class RosterPlayer(
        val id: String,
        val name: String,
        val team: Int,
        val isAi: Boolean,
    )

    @Volatile private var roster: List<RosterPlayer> = emptyList()
    @Volatile private var startedAt: Long = 0
    // Room rules snapshot at game start (defaults: heavy fog, x2.5, nukes on).
    @Volatile private var matchFog: Int = 2
    @Volatile private var matchIncome: Float = 2.5f
    @Volatile private var matchNukesAllowed: Boolean = true
    @Volatile private var sessionId: String = ""
    private val disconnectedIds = mutableSetOf<String>()
    private val surrenderedIds = mutableSetOf<String>()
    private val heartbeatStarted = java.util.concurrent.atomic.AtomicBoolean(false)

    // In-game text is always English / Chinese / Russian.
    private val serverNameTri =
        "Medium Map 1v1 Ranked / 中等地图1v1排位 / Средняя карта 1v1 рейтинг"
    private val siteUrl = "https://rwranked.pythonanywhere.com/"
    private fun welcomeText(): String =
        "$serverNameTri | Site / 网站 / Сайт: $siteUrl | " +
        "1. Register on site / 在网站注册 / Регистрация на сайте " +
        "2. /bind <code/码/код> | " +
        "Fog: high / 雾：大 / Туман: сильный · Money x2.5 / 钱 x2.5 / Деньги x2.5 · " +
        "Nukes: ON ✓ / 核武器：开 ✓ / Ядерное оружие: ВКЛ ✓ | /rankhelp"

    private val apiUrl: String
        get() = (System.getenv("RANKED_API_URL") ?: "http://127.0.0.1:8765").trimEnd('/')
    private val apiToken: String
        get() = System.getenv("RANKED_API_TOKEN") ?: ""

    override fun registerEvents(eventManage: EventManage) {
        eventManage.registerListener(object : EventListenerHost {
            // Default room rules: heavy fog, income x2.5, nukes allowed.
            // RW-HPS fields: fog 0=off/1=basic/2=heavy; nukes=true means
            // NoNukes (banned), so allowed = false. No config keys exist
            // for fog/nukes defaults; defIncome=2.5 is also in config.
            @EventListenerHandler
            fun onServerStart(event: ServerHessStartPort) {
                val data = event.gameModule.gameLinkServerData
                data.fog = 2
                data.income = 2.5f
                data.nukes = false
                startHeartbeat()
            }

            @EventListenerHandler
            fun onPlayerJoin(event: PlayerJoinEvent) {
                event.player.sendSystemMessage(welcomeText())
                sendHeartbeat()
            }

            @EventListenerHandler
            fun onPlayerLeave(event: PlayerLeaveEvent) {
                val player = event.player
                if (event.gameModule.room.isStartGame &&
                    roster.any { it.id == player.connectHexID }) {
                    synchronized(disconnectedIds) { disconnectedIds.add(player.connectHexID) }
                    postAsync("/api/player-event",
                        "{\"kind\":\"disconnect\",\"player_id\":${json(player.connectHexID)}," +
                        "\"name\":${json(player.name)},\"session_id\":${json(sessionId)}}") { }
                }
                sendHeartbeat()
            }

            @EventListenerHandler
            fun onGameStart(event: ServerGameStartEvent) {
                startedAt = System.currentTimeMillis()
                val room = event.gameModule.gameLinkServerData
                matchFog = room.fog
                matchIncome = room.income
                matchNukesAllowed = !room.nukes // nukes=true means NoNukes
                roster = event.gameModule.room.playerManage.playerGroup.map {
                    RosterPlayer(it.connectHexID, it.name, it.team, it.isAi)
                }
                sessionId = "s-$startedAt-" + roster.joinToString("-") { it.id }.hashCode()
                synchronized(disconnectedIds) { disconnectedIds.clear() }
                synchronized(surrenderedIds) { surrenderedIds.clear() }
                sendHeartbeat()
            }

            @EventListenerHandler
            fun onGameOver(event: ServerGameOverEvent) {
                val data = event.gameOverData ?: return
                val winners = data.winPlayerList.toSet()
                val current = roster.ifEmpty {
                    event.gameModule.room.playerManage.playerAll.map {
                        RosterPlayer(it.connectHexID, it.name, it.team, it.isAi)
                    }
                }
                val matchId = data.replayName.ifBlank {
                    "rw-${startedAt}-${data.gameTime}-${data.mapName.hashCode()}"
                }
                // playerData has only the six kill/loss fields; final
                // credits is the one extra real field (PlayerHess.credits).
                val creditsById = event.gameModule.room.playerManage.playerAll
                    .associate { it.connectHexID to it.credits }
                val playersJson = current.joinToString(",") { p ->
                    val stats = data.playerData[p.name]
                    val base = stats?.entries?.joinToString(",") { (k, v) ->
                        "${json(k)}:$v"
                    } ?: ""
                    val credits = creditsById[p.id]
                    val statsJson = listOf(base, credits?.let { "\"credits_end\":$it" })
                        .filter { !it.isNullOrEmpty() }.joinToString(",")
                    """{"player_id":${json(p.id)},"name":${json(p.name)},"team":${p.team},""" +
                        """"winner":${p.name in winners},"is_ai":${p.isAi},""" +
                        """"disconnected":${synchronized(disconnectedIds) { p.id in disconnectedIds }},""" +
                        """"surrendered":${synchronized(surrenderedIds) { p.id in surrenderedIds }},""" +
                        """"stats":{$statsJson}}"""
                }
                val serverName = System.getenv("RANKED_SERVER_NAME") ?: serverNameTri
                val gameVersion = System.getenv("RANKED_GAME_VERSION") ?: ""
                val body = """{"match_id":${json(matchId)},"map":${json(data.mapName)},""" +
                    """"duration_sec":${data.gameTime},"replay_name":${json(data.replayName)},""" +
                    """"started_at":${startedAt / 1000},"ended_at":${System.currentTimeMillis() / 1000},""" +
                    """"fog":$matchFog,"income_multiplier":$matchIncome,""" +
                    """"nukes_allowed":$matchNukesAllowed,"server_name":${json(serverName)},""" +
                    """"game_version":${json(gameVersion)},"snapshot_session":${json(sessionId)},""" +
                    """"players":[$playersJson]}"""
                postAsync("/api/matches", body) { }
            }
        })
    }

    override fun registerServerClientCommands(handler: CommandHandler) {
        fun forward(command: String, args: Array<String>?, player: PlayerHess) {
            val suffix = args?.joinToString(" ")?.trim().orEmpty()
            val text = if (suffix.isEmpty()) "/$command" else "/$command $suffix"
            val body = """{"player_id":${json(player.connectHexID)},""" +
                """"name":${json(player.name)},"text":${json(text)}}"""
            postAsync("/api/command", body) { response ->
                player.sendSystemMessage(extractReply(response))
            }
        }

        handler.register("rank", "#ranked") { args: Array<String>?, player: PlayerHess ->
            forward("rank", args, player)
        }
        handler.register("stats", "[name...]", "#ranked") { args: Array<String>?, player: PlayerHess ->
            forward("stats", args, player)
        }
        handler.register("history", "[name...]", "#ranked") { args: Array<String>?, player: PlayerHess ->
            forward("history", args, player)
        }
        handler.register("top", "#ranked") { args: Array<String>?, player: PlayerHess ->
            forward("top", args, player)
        }
        handler.register("bind", "<code>", "#ranked") { args: Array<String>?, player: PlayerHess ->
            forward("bind", args, player)
        }
        handler.register("rankhelp", "#ranked") { args: Array<String>?, player: PlayerHess ->
            forward("rankhelp", args, player)
        }

        handler.register("report", "<name> <reason>", "#ranked") { args: Array<String>?, player: PlayerHess ->
            forward("report", args, player)
        }
        handler.register("party", "[code]", "#ranked") { args: Array<String>?, player: PlayerHess ->
            forward("party", args, player)
        }
        handler.register("surrender", "#ranked") { _: Array<String>?, player: PlayerHess ->
            synchronized(surrenderedIds) { surrenderedIds.add(player.connectHexID) }
            postAsync("/api/player-event",
                "{\"kind\":\"surrender\",\"player_id\":${json(player.connectHexID)}," +
                "\"name\":${json(player.name)},\"session_id\":${json(sessionId)}}") { }
            player.con?.sendSurrender()
            player.sendSystemMessage("✓ Give up / 已认输 / Вы сдались")
        }

        // Room rules are fixed defaults; /rules only displays them.
        fun rulesText(): String {
            val d = HeadlessModuleManage.hps.gameLinkServerData
            val fogTri = when (d.fog) {
                0 -> "none / 无 / нет"
                1 -> "small / 小 / слабый"
                else -> "high / 大 / сильный"
            }
            val nukesTri = if (d.nukes) "OFF ✗ / 关 ✗ / ВЫКЛ ✗"
                           else "ON ✓ / 开 ✓ / ВКЛ ✓"
            return "$serverNameTri | Rules / 规则 / Правила: " +
                "Fog / 雾 / Туман: $fogTri · Money / 钱 / Деньги x${d.income} · " +
                "Nukes / 核武器 / Ядерное оружие: $nukesTri | " +
                "Site / 网站 / Сайт: $siteUrl"
        }
        handler.register("rules", "#ranked") { _: Array<String>?, player: PlayerHess ->
            player.sendSystemMessage(rulesText())
        }

    }

    private fun startHeartbeat() {
        if (!heartbeatStarted.compareAndSet(false, true)) return
        thread(isDaemon = true, name = "rw-ranked-heartbeat") {
            while (true) {
                try { sendHeartbeat(); sendSnapshot() } catch (e: Exception) {
                    System.err.println("[Ranked] heartbeat failed: ${e.message}")
                }
                Thread.sleep(30_000)
            }
        }
    }

    private fun sendHeartbeat() {
        val room = HeadlessModuleManage.hps.room
        val players = room.playerManage.playerGroup.joinToString(",") {
            "{\"name\":${json(it.name)},\"team\":${it.team},\"is_ai\":${it.isAi}}"
        }
        val roomName = System.getenv("RANKED_SERVER_NAME") ?: serverNameTri
        val state = if (room.isStartGame) "playing" else "waiting"
        postAsync("/api/heartbeat",
            "{\"room_name\":${json(roomName)},\"map\":${json(room.maps.mapName)}," +
            "\"state\":\"$state\",\"players\":[$players]}") { }
    }

    private fun sendSnapshot() {
        val room = HeadlessModuleManage.hps.room
        if (!room.isStartGame || sessionId.isBlank() || startedAt == 0L) return
        val tSec = ((System.currentTimeMillis() - startedAt) / 1000).toInt()
        val players = room.playerManage.playerAll.joinToString(",") { p ->
            val killed = p.unitsKilled + p.buildingsKilled + p.experimentalsKilled
            val lost = p.unitsLost + p.buildingsLost + p.experimentalsLost
            "{\"player_id\":${json(p.connectHexID)},\"name\":${json(p.name)}," +
            "\"killed\":$killed,\"lost\":$lost,\"credits\":${p.credits}}"
        }
        postAsync("/api/snapshots",
            "{\"session_id\":${json(sessionId)},\"t_sec\":$tSec,\"players\":[$players]}") { }
    }

    private fun postAsync(path: String, body: String, onOk: (String) -> Unit) {
        thread(isDaemon = true, name = "rw-ranked-http") {
            try {
                val conn = URL(apiUrl + path).openConnection() as HttpURLConnection
                conn.requestMethod = "POST"
                conn.connectTimeout = 3000
                conn.readTimeout = 5000
                conn.doOutput = true
                conn.setRequestProperty("Content-Type", "application/json; charset=utf-8")
                conn.setRequestProperty("X-Ranked-Token", apiToken)
                conn.outputStream.use { it.write(body.toByteArray(Charsets.UTF_8)) }
                val stream = if (conn.responseCode in 200..299) conn.inputStream else conn.errorStream
                val response = stream?.bufferedReader(Charsets.UTF_8)?.use { it.readText() }.orEmpty()
                if (conn.responseCode in 200..299) onOk(response)
                else System.err.println("[Ranked] $path HTTP ${conn.responseCode}: $response")
            } catch (e: Exception) {
                System.err.println("[Ranked] $path failed: ${e.message}")
            }
        }
    }

    private fun extractReply(response: String): String {
        val match = Regex(""""reply"\s*:\s*"((?:\\.|[^"\\])*)"""").find(response)
            ?: return "✗ No reply / 没回复 / Нет ответа"
        return match.groupValues[1]
            .replace("\\\"", "\"")
            .replace("\\n", " ")
            .replace("\\\\", "\\")
    }

    private fun json(value: String): String = buildString {
        append('"')
        for (ch in value) {
            when (ch) {
                '"' -> append("\\\"")
                '\\' -> append("\\\\")
                '\n' -> append("\\n")
                '\r' -> append("\\r")
                '\t' -> append("\\t")
                else -> if (ch.code < 0x20) append("\\u%04x".format(ch.code)) else append(ch)
            }
        }
        append('"')
    }
}
