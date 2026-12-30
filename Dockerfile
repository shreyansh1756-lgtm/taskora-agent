FROM python:3.13-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY . .
RUN useradd --create-home app && mkdir /data && chown app /data
USER app
ENV HOST=0.0.0.0 TASKORA_DB=/data/taskora.db
EXPOSE 8000
CMD ["python", "-m", "taskora"]
