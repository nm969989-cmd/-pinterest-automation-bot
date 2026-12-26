FROM mcr.microsoft.com/playwright/python:v1.52.0-noble

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY scraper.py watchlist.example.json ./
RUN mkdir -p /data

ENV DB_PATH=/data/prices.db
CMD ["python", "scraper.py"]
