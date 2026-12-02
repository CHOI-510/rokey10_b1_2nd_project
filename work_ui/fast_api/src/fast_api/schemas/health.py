from pydantic import BaseModel


class HealthStatus(BaseModel):
    ok: bool
    rosbridge_connected: bool
