FROM python:3.12-slim
RUN pip install --no-cache-dir slither-analyzer==0.11.6 && solc-select install 0.8.26 && solc-select use 0.8.26
ENV PYTHONDONTWRITEBYTECODE=1
