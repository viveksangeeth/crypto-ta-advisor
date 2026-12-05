FROM python:3.12-slim
WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
COPY pyproject.toml README.md ./
COPY ta_advisor ./ta_advisor
RUN pip install --no-cache-dir .
RUN useradd --create-home advisor
USER advisor
EXPOSE 8000
HEALTHCHECK CMD python -c "import urllib.request;urllib.request.urlopen('http://localhost:8000/health')"
CMD ["uvicorn", "ta_advisor.api.app:app", "--host", "0.0.0.0", "--port", "8000"]
