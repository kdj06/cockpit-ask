FROM python:3.12-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY app.py sql_guard.py ./
RUN useradd --system --no-create-home api
USER api
EXPOSE 8000
# QUERY_API_KEY and DATABASE_URL must be passed in at run time; they are never baked into the image.
CMD ["uvicorn", "app:app", "--host", "0.0.0.0", "--port", "8000", "--proxy-headers"]
