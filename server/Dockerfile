FROM python:3.13-slim
WORKDIR /app
COPY requirements.txt requirements.lock ./
RUN pip install --no-cache-dir -r requirements.txt -c requirements.lock && pip check
COPY . .
CMD ["uvicorn", "main:app", "--host", "0.0.0.0"]
