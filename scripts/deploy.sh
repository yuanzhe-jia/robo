#!/bin/bash

# Robo Advisor 部署脚本
# 用于在云服务器上配置 systemd 服务和定时任务

set -e

# 检测项目目录（默认为脚本所在目录的父目录）
if [ -z "$PROJECT_DIR" ]; then
    PROJECT_DIR="$(cd "$(dirname "$0")" && cd .. && pwd)"
fi

# 检测 Python 路径
if [ -z "$PYTHON_PATH" ]; then
    PYTHON_PATH=$(which python3.11 || which python3)
fi

echo "=== Robo Advisor 部署脚本 ==="
echo "项目目录: $PROJECT_DIR"
echo "Python 路径: $PYTHON_PATH"
echo ""

# 检查项目目录是否存在
if [ ! -d "$PROJECT_DIR" ]; then
    echo "错误: 项目目录不存在: $PROJECT_DIR"
    exit 1
fi

# 检查 Python 版本
PYTHON_VERSION=$($PYTHON_PATH --version 2>&1 | cut -d' ' -f2)
echo "Python 版本: $PYTHON_VERSION"

# 创建必要目录
echo "创建必要目录..."
mkdir -p "$PROJECT_DIR/logs"
mkdir -p "$PROJECT_DIR/data/cache"

# 设置目录权限（确保 ubuntu 用户可读写）
echo "设置目录权限..."
sudo chown -R ubuntu:ubuntu "$PROJECT_DIR/logs"
sudo chown -R ubuntu:ubuntu "$PROJECT_DIR/data"
sudo chmod -R 755 "$PROJECT_DIR/data"

# 如果数据库文件存在，确保 ubuntu 用户有读写权限
if [ -f "$PROJECT_DIR/data/recommendations.db" ]; then
    echo "设置数据库文件权限..."
    sudo chown ubuntu:ubuntu "$PROJECT_DIR/data/recommendations.db"
    sudo chmod 644 "$PROJECT_DIR/data/recommendations.db"
fi

# 安装依赖
echo "安装项目依赖..."
cd "$PROJECT_DIR"
$PYTHON_PATH -m pip install -r requirements.txt -q

# 安装项目包（可编辑模式）
echo "安装项目包..."
$PYTHON_PATH -m pip install -e . -q

# 创建 systemd 配置文件的临时副本
echo "准备 systemd 配置文件..."
SERVICE_TMP=$(mktemp)
PRECOMPUTE_TMP=$(mktemp)

cp "$PROJECT_DIR/scripts/robo-advisor.service" "$SERVICE_TMP"
cp "$PROJECT_DIR/scripts/robo-advisor-precompute.service" "$PRECOMPUTE_TMP"

# 更新路径（使用 sed 兼容模式）
sed -i.bak "s|/path/to/robo-advisor|$PROJECT_DIR|g" "$SERVICE_TMP"
sed -i.bak "s|/path/to/robo-advisor|$PROJECT_DIR|g" "$PRECOMPUTE_TMP"
sed -i.bak "s|/usr/bin/python3|$PYTHON_PATH|g" "$SERVICE_TMP"
sed -i.bak "s|/usr/bin/python3|$PYTHON_PATH|g" "$PRECOMPUTE_TMP"

# 删除备份文件
rm -f "$SERVICE_TMP.bak" "$PRECOMPUTE_TMP.bak"

# 复制 systemd 配置文件到系统目录
echo "安装 systemd 服务文件..."
sudo cp "$SERVICE_TMP" /etc/systemd/system/robo-advisor.service
sudo cp "$PRECOMPUTE_TMP" /etc/systemd/system/robo-advisor-precompute.service
sudo cp "$PROJECT_DIR/scripts/robo-advisor-precompute.timer" /etc/systemd/system/robo-advisor-precompute.timer

# 清理临时文件
rm -f "$SERVICE_TMP" "$PRECOMPUTE_TMP"

# 重新加载 systemd 配置
echo "重新加载 systemd 配置..."
sudo systemctl daemon-reload

# 启用并启动 HTTP 服务
echo "启用并启动 HTTP 服务..."
sudo systemctl enable robo-advisor.service
sudo systemctl start robo-advisor.service

# 启用定时器
echo "启用定时器..."
sudo systemctl enable robo-advisor-precompute.timer
sudo systemctl start robo-advisor-precompute.timer

# 显示服务状态
echo ""
echo "=== 服务状态 ==="
sudo systemctl status robo-advisor.service --no-pager
echo ""
sudo systemctl list-timers robo-advisor-precompute.timer --no-pager

echo ""
echo "=== 部署完成 ==="
echo "HTTP 服务: http://0.0.0.0:8080"
echo "定时任务: 每周一至周五 18:00 执行预计算"
echo ""
echo "常用命令:"
echo "  查看服务状态: sudo systemctl status robo-advisor"
echo "  查看定时器:   sudo systemctl list-timers robo-advisor-precompute"
echo "  手动预计算:   sudo systemctl start robo-advisor-precompute"
echo "  查看日志:     tail -f $PROJECT_DIR/logs/precompute.log"