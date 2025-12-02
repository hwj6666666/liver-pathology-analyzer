#!/bin/bash

# 肝病理知识图谱系统 - 一键启动脚本

set -e

# 颜色输出
RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
BLUE='\033[0;34m'
NC='\033[0m' # No Color

echo -e "${BLUE}========================================${NC}"
echo -e "${BLUE}  Liver Pathology Analyzer - 启动脚本${NC}"
echo -e "${BLUE}========================================${NC}\n"

# 检查 Docker 是否安装
if ! command -v docker &> /dev/null; then
    echo -e "${RED}[ERROR] Docker 未安装，请先安装 Docker${NC}"
    exit 1
fi

if ! command -v docker-compose &> /dev/null; then
    echo -e "${RED}[ERROR] docker-compose 未安装，请先安装 docker-compose${NC}"
    exit 1
fi

# 检查 .env 文件
if [ ! -f .env ]; then
    echo -e "${YELLOW}[WARN] .env 文件不存在，使用默认配置${NC}"
    if [ -f .env.example ]; then
        echo -e "${YELLOW}[INFO] 从 .env.example 创建 .env 文件${NC}"
        cp .env.example .env
    fi
fi

# 停止并清理旧容器（如果存在）
echo -e "${BLUE}[INFO] 清理旧容器...${NC}"
docker-compose down 2>/dev/null || true

# 构建镜像
echo -e "${BLUE}[INFO] 构建 Docker 镜像...${NC}"
docker-compose build

# 启动服务
echo -e "${BLUE}[INFO] 启动服务...${NC}"
docker-compose up -d neo4j

# 等待 Neo4j 就绪
echo -e "${YELLOW}[INFO] 等待 Neo4j 启动（最多 60 秒）...${NC}"
timeout=60
elapsed=0
while [ $elapsed -lt $timeout ]; do
    if docker-compose exec -T neo4j cypher-shell -u neo4j -p password "RETURN 1" > /dev/null 2>&1; then
        echo -e "${GREEN}[SUCCESS] Neo4j 已就绪${NC}"
        break
    fi
    sleep 2
    elapsed=$((elapsed + 2))
    echo -n "."
done

if [ $elapsed -ge $timeout ]; then
    echo -e "\n${RED}[ERROR] Neo4j 启动超时${NC}"
    exit 1
fi

echo ""

# 显示服务状态
echo -e "${BLUE}[INFO] 服务状态：${NC}"
docker-compose ps

echo ""
echo -e "${GREEN}========================================${NC}"
echo -e "${GREEN}  服务启动成功！${NC}"
echo -e "${GREEN}========================================${NC}\n"

echo -e "Neo4j 浏览器: ${BLUE}http://localhost:7474${NC}"
echo -e "Neo4j 用户名: ${YELLOW}neo4j${NC}"
echo -e "Neo4j 密码:   ${YELLOW}password${NC}\n"

echo -e "使用以下命令进入交互式模式："
echo -e "  ${BLUE}docker-compose run --rm app${NC}"
echo ""
echo -e "或使用批处理模式导入数据："
echo -e "  ${BLUE}docker-compose run --rm app python3 scripts/interactive_main.py -i data${NC}"
echo ""

# 询问是否立即进入交互式模式
read -p "是否立即进入交互式模式？(y/n，默认n): " -n 1 -r
echo
if [[ $REPLY =~ ^[Yy]$ ]]; then
    echo -e "${BLUE}[INFO] 进入交互式模式...${NC}\n"
    docker-compose run --rm app
else
    echo -e "${YELLOW}[INFO] 服务已在后台运行，使用上述命令进入交互式模式${NC}"
fi

