from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.responses import JSONResponse

from fast_api.integrations.rosbridge import CameraBridge, CameraSettings


@asynccontextmanager
async def lifespan(app: FastAPI):
    bridge = CameraBridge(CameraSettings.from_env())
    app.state.cameras = bridge
    bridge.start()
    try:
        yield
    finally:
        await bridge.stop()


app = FastAPI(lifespan=lifespan)


@app.get("/")
def read_root():
    return {"Hello": "World"}


@app.get("/items/{item_id}")
def read_item(item_id: int, q: str | None = None):
    return {"item_id": item_id, "q": q}


@app.get("/api/cameras")
async def camera_status(request: Request):
    return JSONResponse(request.app.state.cameras.status(), headers={"Cache-Control": "no-store"})


@app.get("/api/cameras/{camera}/frame")
async def camera_frame(camera: str, request: Request):
    bridge = request.app.state.cameras
    camera = camera.upper()
    if camera not in bridge.settings.topics:
        raise HTTPException(404, "Unknown camera")
    jpeg = bridge.snapshot(camera)
    if jpeg is None:
        raise HTTPException(503, "Camera signal unavailable", headers={"Cache-Control": "no-store", "Retry-After": "1"})
    return Response(jpeg, media_type="image/jpeg", headers={"Cache-Control": "no-store"})


@app.get("/health")
async def health(request: Request):
    return {"ok": True, "rosbridge_connected": request.app.state.cameras.connected}
