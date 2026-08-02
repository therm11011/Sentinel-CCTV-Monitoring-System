from dataclasses import dataclass
import json
import os

from kasa import Discover, Module
from kasa.exceptions import KasaException


class TapoError(RuntimeError):
    pass


@dataclass(frozen=True)
class TapoConfig:
    host: str
    username: str
    password: str


def load_tapo_devices() -> dict[str, TapoConfig]:
    raw = os.getenv("SENTINEL_TAPO_CAMERAS", "[]")
    try:
        values = json.loads(raw)
        if not isinstance(values, list):
            raise TypeError("Tapo configuration must be an array")
        devices = {}
        for value in values:
            config = dict(value)
            camera_id = config.pop("camera_id")
            if camera_id in devices:
                raise ValueError(f"Duplicate Tapo camera ID: {camera_id}")
            devices[camera_id] = TapoConfig(**config)
        return devices
    except (json.JSONDecodeError, KeyError, TypeError, ValueError) as error:
        raise RuntimeError(
            "SENTINEL_TAPO_CAMERAS must be a valid camera array with unique camera_id values"
        ) from error


async def privacy_status(config: TapoConfig) -> bool:
    device = None
    try:
        device = await Discover.discover_single(
            config.host, username=config.username, password=config.password
        )
        if device is None:
            raise TapoError("Tapo camera was not discovered")
        await device.update()
        lens_mask = device.modules.get(Module.LensMask)
        if lens_mask is None:
            raise TapoError("Camera does not expose hardware privacy mode")
        return lens_mask.enabled
    except KasaException as error:
        raise TapoError(f"Tapo camera request failed: {error}") from error
    finally:
        if device is not None:
            await device.disconnect()


async def set_privacy(config: TapoConfig, enabled: bool) -> bool:
    device = None
    try:
        device = await Discover.discover_single(
            config.host, username=config.username, password=config.password
        )
        if device is None:
            raise TapoError("Tapo camera was not discovered")
        await device.update()
        lens_mask = device.modules.get(Module.LensMask)
        if lens_mask is None:
            raise TapoError("Camera does not expose hardware privacy mode")
        await lens_mask.set_enabled(enabled)
        await device.update()
        return lens_mask.enabled
    except KasaException as error:
        raise TapoError(f"Tapo camera request failed: {error}") from error
    finally:
        if device is not None:
            await device.disconnect()
