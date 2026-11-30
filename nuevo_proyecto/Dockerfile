FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    STREAMLIT_BROWSER_GATHER_USAGE_STATS=false

WORKDIR /app
RUN useradd --create-home --uid 10001 qualachat \
    && install -d -o qualachat -g qualachat /app/data/runtime

COPY pyproject.toml requirements.lock.txt ./
COPY src/ ./src/
RUN python -m pip install --no-cache-dir -r requirements.lock.txt

COPY app.py ./
COPY .streamlit/config.toml ./.streamlit/config.toml
COPY data/sources/ ./data/sources/

USER qualachat
EXPOSE 8501
CMD ["python", "-m", "streamlit", "run", "app.py", "--server.address=0.0.0.0", "--server.port=8501", "--server.headless=true"]
