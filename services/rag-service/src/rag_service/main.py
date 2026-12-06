import logging

from fastapi import FastAPI

from rag_service.api.routes import router

logging.basicConfig(level=logging.INFO)

app = FastAPI(title="FinRAG - Financial Research Assistant", version="0.1.0")
app.include_router(router)
