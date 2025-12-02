# Liver Pathology Analyzer

基于 Neo4j 的肝纤维化病理切片分析系统，支持病例文本解析、特征抽取、F分级评估和知识图谱存储。

## 功能特性

- 📝 **病例文本解析**：支持中英文混合的病例文本，自动抽取结构化信息
- 🔍 **特征识别**：识别桥接、假小叶、汇管区纤维化等关键特征
- 📊 **F分级评估**：根据特征组合自动给出 F0-F6 分级
- 🗄️ **知识图谱存储**：使用 Neo4j 存储病例、病灶、特征等关系数据
- 🤖 **LLM 增强**：可选集成 DeepSeek API 提升文本理解能力
- 💬 **交互式模式**：支持交互式输入病例文本

## 快速开始

### 前置要求

- Docker 和 Docker Compose
- （可选）DeepSeek API Key（用于 LLM 功能）

### 一键启动

```bash
# 给启动脚本添加执行权限（首次运行）
chmod +x start.sh

# 启动所有服务
./start.sh
```

启动脚本会自动：
1. 检查 Docker 环境
2. 构建 Docker 镜像
3. 启动 Neo4j 数据库
4. 等待服务就绪
5. 可选择进入交互式模式

### 手动启动

```bash
# 启动 Neo4j
docker-compose up -d neo4j

# 等待 Neo4j 就绪后，进入交互式模式
docker-compose run --rm app

# 或批处理导入数据
docker-compose run --rm app python3 scripts/interactive_main.py -i data
```

## 使用方式

### 交互式模式

```bash
docker-compose run --rm app
# 或
docker-compose run --rm app python3 scripts/interactive_main.py
```

在交互式模式下：
- 输入病例文本（支持多行）
- 输入 `END` 或空行结束输入
- 输入 `quit` 或 `exit` 退出
- 输入 `help` 查看示例格式

### 批处理模式

```bash
# 导入整个目录
docker-compose run --rm app python3 interactive_main.py -i data

# 导入单个文件
docker-compose run --rm app python3 scripts/interactive_main.py -i data/case1.txt

# 使用通配符
docker-compose run --rm app python3 scripts/interactive_main.py -i 'data/case*.txt'
```

### 其他工具

```bash
# 运行分级评估
docker-compose run --rm app python3 scripts/kg_grade.py

# 生成报告
docker-compose run --rm app python3 scripts/kg_report.py --out report.csv --pairs pairs.csv

# 调试单个病例
docker-compose run --rm app python3 scripts/debug_case111.py
```

## 配置

### 环境变量

创建 `.env` 文件（可参考 `env.example`）：

```bash
# Neo4j 配置
NEO4J_URI=bolt://neo4j:7687
NEO4J_USER=neo4j
NEO4J_PASSWORD=password

# DeepSeek API（可选）
DEEPSEEK_API_KEY=your_api_key_here
DEEPSEEK_MODEL=deepseek-chat
```

### Neo4j 访问

- **浏览器界面**: http://localhost:7474
- **Bolt 连接**: bolt://localhost:7687
- **默认用户名**: neo4j
- **默认密码**: password

## 项目结构

```
.
├── src/                     # 源代码目录
│   ├── core/               # 核心功能模块
│   │   ├── parser.py       # L1 抽取层：文本解析
│   │   ├── grader.py       # L2 分级层：F 分级评估
│   │   └── ingester.py     # L3 入库层：Neo4j 数据入库
│   ├── utils/              # 工具函数模块
│   │   ├── llm.py          # LLM 调用封装
│   │   └── text_utils.py   # 文本处理工具
│   └── config.py           # 配置模块（Neo4j、LLM 等）
├── scripts/                # 可执行脚本
│   ├── interactive_main.py # 交互式主程序
│   ├── kg_grade.py         # 分级评估工具
│   ├── kg_report.py        # 报告生成工具
│   ├── kg_ingest_cn.py     # 旧版导入脚本
│   └── debug_case111.py    # 调试工具
├── data/                    # 病例数据目录
├── test/                    # 测试数据目录
├── Dockerfile               # Docker 镜像配置
├── docker-compose.yml       # Docker Compose 配置
├── requirements.txt         # Python 依赖
├── start.sh                 # 一键启动脚本
└── README.md               # 本文档
```

## 系统架构

### 三层架构

1. **L1 抽取层** (`parse_case_text`)
   - 文本规范化
   - 字段抽取（患者信息、染色质量、纤维化程度等）
   - 病灶分割和特征识别

2. **L2 分级层** (`grade_case`)
   - 根据特征组合和纤维化程度
   - 生成 F 分级（F0-F6）
   - 生成分级理由

3. **L3 入库层** (`ingest_struct`)
   - 写入 Neo4j 图数据库
   - 建立节点和关系

### 数据模型

- **Slice**: 切片节点
- **Lesion**: 病灶节点
- **Feature**: 特征节点（桥接、假小叶等）
- **Metadata**: 患者元数据
- **Staining**: 染色质量
- **Fibrosis**: 纤维化程度
- **Grade**: 分级结果

## 开发

### 本地开发（不使用 Docker）

```bash
# 安装依赖
pip install -r requirements.txt

# 启动 Neo4j（需要本地安装 Neo4j）
# 或使用 Docker 只启动 Neo4j：
docker-compose up -d neo4j

# 运行程序
python3 scripts/interactive_main.py
```

### 停止服务

```bash
# 停止所有服务
docker-compose down

# 停止并删除数据卷（会删除 Neo4j 数据）
docker-compose down -v
```

## 故障排查

### Neo4j 连接失败

```bash
# 检查 Neo4j 是否运行
docker-compose ps

# 查看 Neo4j 日志
docker-compose logs neo4j

# 重启 Neo4j
docker-compose restart neo4j
```

### 端口冲突

如果 7474 或 7687 端口被占用，修改 `docker-compose.yml` 中的端口映射。

## 许可证

MIT License

