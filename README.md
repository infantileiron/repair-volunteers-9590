# 补轮公益社·自行车补胎义工荐班

公益自行车补胎班按课堂培训、技能、沟通语言和当前可用时段推荐义工，派班复核与取消记录可追溯。

## 本地运行

运行环境为 Python 3.11.2。只使用标准库，SQLite 以 WAL 模式保存状态。

```sh
python3 -m app seed
python3 -m app demo
python3 -m app deltas --limit 4
python3 -m app --actor demo-viewer --role viewer search examples/query.json
python3 -m app --actor demo-viewer --role viewer search examples/dirty-query.json
python3 -m app operate examples/operation.json --key sample-operation
python3 -m app shift-open examples/shift-open.json
python3 -m app shift-accept examples/shift-accept.json
# 回执需要第 4、5 两版都已开出班；examples/receipt.json 示例以周末 50/50 分站班量对比
python3 -m app receipt examples/receipt.json
python3 -m unittest
```

正常样例首条结果为 `vol-qin`。异常样例命令报告结构化输入错误。

## 业务流程

- 08:10 更新周末补胎班的需要与方言协助
- 08:25 读取培训和可用时段推荐前三位
- 08:30 编辑给第一候选人建立待审派班
- 08:45 发布员复核，锁定该义工重叠时段
- 09:00 接到取消后撤销派班，回看重新计算的候选名单

## HTTP 服务

设置三个不同的 CATALOG_*_TOKEN 后运行 `python3 -m app serve --seed`。使用 Docker 时，也可运行 `docker compose up --build`。默认绑定同机的 8000 端口。

可用接口见 [HTTP 字段](docs/http.md)，上线与回滚规则见 [变更发布](docs/releases.md)。
