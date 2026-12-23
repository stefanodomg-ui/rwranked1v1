# ranked_1v1_crossing — 排位 1v1 地图

> Note: preview PNGs mentioned below are generated locally and are not included in this public repository (`.gitignore`).
> 注：下文提到的预览 PNG 为本地生成，不在本公开仓库内。

80×56 格、每格 20px、左右对称的轻量 1v1 排位图。出生点不变：
蓝方指挥中心 (8,27)、红方 (71,27)，建造者 (12,27) / (67,27)；
8 个资源池中心不变：(10,17)、(10,38)、(69,17)、(69,38)、
(27,27)、(52,27)、(39,14)、(40,41)。

## 地形（v3 干净两材质）

用户指出 v2 问题后重做：过渡方向错误、绿色尖齿/孤立块/缺口、
亮绿短草色块、粉色沙地、破碎石十字、中央竖路 1 格草缝。

- 根因：v2 把左半边图块 ID 直接复制到右半边；过渡图块有方向
  （左边缘 id 3 的镜像应是右边缘 id 5），复制导致右半边和中央
  接缝全部错向。v3 由对称材质掩码逐格选过渡图块，不再复制。
- 只用两材质：长草 `terrain/Long Grass.tsx`（变体 0/1/2，
  少量土斑 5/6/7、小石 18/23）+ 土路 `terrain/Dirt.tsx`
  （变体 0/1/2，少量 5/6/7、弹坑 8/9），边缘用
  `ridges/LongGrass Dirt - Flat.tsx` 边/凸角/凹角过渡。
- 删除短草色块、沙地、石十字；中央竞技场改为整片土地区。
- 形状加宽且无抖动：主路 6 格、侧翼/竖向连接 3 格、
  中央竖路 4 格连续无接缝；掩码做形态学清理，
  去 1 格尖齿与缺口。资源池为方形土垫。
- 装饰（Items 层，对称、避开道路/资源/出生点）：
  `decoration.tsx` 约 142 格，`misc.tsx` 树木 id 10–14 共 30 棵。
- 资源池为原版 `misc.tsx` 3×3 图块 id 0–8（中心 id 4 带
  `res_pool` 属性），与原版示例图 `[p2]example_skirmish_(2p).tmx`
  的摆放一致；单位为 `units.tsx`；Triggers 含 `map_info`
  （type=skirmish）。
- 矿贴图修正：旧预览跳过原版资源池图块、自绘亮绿水晶圆环，
  已删除；预览现在直接用本地原版 `bitmaps/misc.png` 的 id 0–8
  真实像素渲染（深绿圆池加土色边缘），放大目检与原版一致。
  TMX 本身未改（生成前后哈希相同）。

## 文件

- `ranked_1v1_crossing.tmx` — 地图本体，引用游戏标准图块集相对路径，
  放到 Rusted Warfare 的 `mods/maps` 目录即可。
- `ranked_1v1_crossing_preview.png` — 1920×1344 预览，
  用本地游戏图块真实纹理渲染；已放大目检中央与右半边，
  无尖齿、孤立块、缺口和中央草缝。
- `ranked_1v1_crossing_map.png` — 160×112 缩略图。
- `ranked_1v1_crossing_validation.json` — 校验结果。
- `generate_ranked_map.py` — 生成脚本（可复现）。

## 校验与未实测说明

已校验：XML 可解析、80×56、20px、Ground 全填满、材质左右对称、
过渡图块镜像选向而非复制、无透明地面图块、8 个完整原版
`misc.tsx` id 0–8 资源池（中心 id 4 = res_pool）、
出生点/建造者位置、装饰与树木对称、map_info type=skirmish、
预览 1920px 宽且资源池为原版贴图、无自绘水晶。

**游戏内未实测**：尚未在 Rusted Warfare 客户端/RW-HPS 中实际加载，
寻路、树木占格和资源池表现需进游戏确认后再上排位池。

## 1v1 地图池（18 张）

只做 1v1：crossing 加 17 张新图，共 18 张不同类型（草原、沙漠、
雪地、火山熔岩、海岛、河流桥、峡谷、森林、城市、沼泽、中央高地、
双路、单路、富矿快攻小图、贫矿运营大图、南北对峙、斜向对峙）。
清单见 `map_pool.json`，总览 `map_pack_overview.png`，生成脚本
`generate_map_pool.py`。每张原版图块、原版 misc 矿、左右/上下/旋转
对称、2 出生点、陆路连通校验、1920px 预览。**游戏内未实测。**

服务器：`deploy/configure-rw-hps.py` 把 18 张 .tmx 复制到 RW-HPS
`data/maps/` 并写 `data/ranked_map_pool.json` 轮换顺序；游戏内
`.maps` 看列表、`.map <id>` 切换（RW-HPS 无自动轮换配置）。
战绩网站：首页“1v1 地图池”区展示 18 张，`GET /api/maps` 返回清单。

## 18 张重做（2026-12-23）

用户反馈多张类似且有尖齿/接缝问题后，18 张全部重新设计：十字四象限、环形路、绿洲链、冰湖绕行、熔岩裂谷双桥、岛链、S河弯双桥、峡谷S弯、森林迷宫、街区网格、浅滩水网、同心台阶、双隘口、单隘口、中心富矿、边角贫矿、上下三桥、斜向旋转。矿垫改圆形，熔岩/水边去掉错向过渡图块。游戏内未实测。
