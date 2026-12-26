# 追剧日历的 AniList 季度番剧榜单

这里长期保存历年春、夏、秋、冬四季的番剧榜单，并提供追剧日历「近期上线 → 待播番剧」读取的榜单。所有条目都有 AniList ID 和 Fribb 提供的 TMDB 电影或剧集 ID。

- `data/<年份>/winter.json`、`spring.json`、`summer.json` 和 `fall.json` 保存季度榜单。归档从能匹配到的最早年份开始，覆盖至至少下一年。缺少明确季度的条目无法归类，没有映射条目的季度保留空列表。
- `data/anilist-upcoming.json` 汇总 AniList 上当季未开播及后续四季的番剧，按季度先后排列。每季先显示 TMDB 有中文标题的作品，再按 AniList 人气从高到低排列。同一 TMDB 作品只显示在匹配到的最早季度。
- `data/anilist-upcoming-safe.json` 是工作流根据 TMDB `adult` 字段过滤后的公开版本，保留完整文件的排序并重新编号。客户端读取这个文件。

GitHub Actions 每天刷新待播榜，每周一刷新历史归档。工作流可手动触发，填写 `start_year` 和 `end_year` 可指定回填范围。文件有内容变动时才提交，已有年份目录保留，历次更新可在 Git 历史里查询。

历年榜单使用开放数据集的季度和综合评分，只纳入有 AniList 链接且匹配到 TMDB 的条目。AniList API 只提供当季和下季的实时排期，其使用条款限制批量归档。[历史数据集](https://github.com/manami-project/anime-offline-database) · [AniList API 条款](https://docs.anilist.co/guide/terms-of-use)

榜单数据库按 ODbL 1.0 发布。[Fribb 映射](https://github.com/Fribb/anime-lists) · [数据许可证](data/LICENSE)
