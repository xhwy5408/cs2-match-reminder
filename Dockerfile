FROM python:3.13-slim

# 禁止生成 .pyc 文件，并关闭 stdout/stderr 缓冲以便 docker logs 实时输出
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app

# 先拷贝依赖清单并安装，充分利用 Docker 分层缓存（改业务代码时无需重装依赖）
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# 创建非 root 运行用户（最小权限原则）
RUN addgroup --system appuser && adduser --system --ingroup appuser appuser

# 再拷贝应用代码与静态前端文件并赋予属主
COPY --chown=appuser:appuser app ./app

USER appuser

EXPOSE 8000

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
