import os
import logging
# SDK request dumps and exception chains can contain credentials.
logging.disable(logging.CRITICAL)
os.environ["TRUST_CLOUD"] = "1"
os.environ["TIME_BUDGET"] = "205"
from backend.main import app
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

@app.exception_handler(RequestValidationError)
async def invalid_request(request, exc):
    return JSONResponse({"detail":"Invalid request."}, 422)
