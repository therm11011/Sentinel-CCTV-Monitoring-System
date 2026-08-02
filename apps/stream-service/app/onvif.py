import base64
from dataclasses import dataclass
from datetime import UTC, datetime
import hashlib
import json
import os
import secrets
from urllib.parse import urlparse
from xml.etree import ElementTree as ET

import httpx


SOAP = "http://www.w3.org/2003/05/soap-envelope"
DEVICE = "http://www.onvif.org/ver10/device/wsdl"
MEDIA = "http://www.onvif.org/ver10/media/wsdl"
PTZ = "http://www.onvif.org/ver20/ptz/wsdl"
EVENTS = "http://www.onvif.org/ver10/events/wsdl"
SCHEMA = "http://www.onvif.org/ver10/schema"
WSA = "http://www.w3.org/2005/08/addressing"
WSNT = "http://docs.oasis-open.org/wsn/b-2"
WSSE = "http://docs.oasis-open.org/wss/2004/01/oasis-200401-wss-wssecurity-secext-1.0.xsd"
WSU = "http://docs.oasis-open.org/wss/2004/01/oasis-200401-wss-wssecurity-utility-1.0.xsd"
PASSWORD_DIGEST = (
    "http://docs.oasis-open.org/wss/2004/01/"
    "oasis-200401-wss-username-token-profile-1.0#PasswordDigest"
)
BASE64_BINARY = (
    "http://docs.oasis-open.org/wss/2004/01/"
    "oasis-200401-wss-soap-message-security-1.0#Base64Binary"
)


class OnvifError(RuntimeError):
    pass


@dataclass(frozen=True)
class DeviceConfig:
    host: str
    port: int = 80
    username: str = ""
    password: str = ""
    scheme: str = "http"
    verify_tls: bool = True

    @property
    def device_url(self) -> str:
        return f"{self.scheme}://{self.host}:{self.port}/onvif/device_service"


def load_devices() -> dict[str, DeviceConfig]:
    raw = os.getenv("SENTINEL_ONVIF_CAMERAS", "{}")
    try:
        values = json.loads(raw)
        if isinstance(values, list):
            devices = {}
            for value in values:
                config = dict(value)
                camera_id = config.pop("camera_id")
                if camera_id in devices:
                    raise ValueError(f"Duplicate ONVIF camera ID: {camera_id}")
                devices[camera_id] = DeviceConfig(**config)
            return devices
        if isinstance(values, dict):
            return {camera_id: DeviceConfig(**config) for camera_id, config in values.items()}
        raise TypeError("ONVIF configuration must be an array or object")
    except (json.JSONDecodeError, KeyError, TypeError, ValueError) as error:
        raise RuntimeError(
            "SENTINEL_ONVIF_CAMERAS must be valid camera JSON with unique camera_id values"
        ) from error


def _security_header(config: DeviceConfig) -> ET.Element:
    nonce = secrets.token_bytes(20)
    created = datetime.now(UTC).isoformat(timespec="milliseconds").replace("+00:00", "Z")
    digest = base64.b64encode(
        hashlib.sha1(nonce + created.encode() + config.password.encode()).digest()
    ).decode()
    security = ET.Element(f"{{{WSSE}}}Security")
    token = ET.SubElement(security, f"{{{WSSE}}}UsernameToken")
    ET.SubElement(token, f"{{{WSSE}}}Username").text = config.username
    password = ET.SubElement(token, f"{{{WSSE}}}Password", {"Type": PASSWORD_DIGEST})
    password.text = digest
    encoded_nonce = ET.SubElement(token, f"{{{WSSE}}}Nonce", {"EncodingType": BASE64_BINARY})
    encoded_nonce.text = base64.b64encode(nonce).decode()
    ET.SubElement(token, f"{{{WSU}}}Created").text = created
    return security


def _envelope(config: DeviceConfig, body: ET.Element) -> bytes:
    envelope = ET.Element(f"{{{SOAP}}}Envelope")
    header = ET.SubElement(envelope, f"{{{SOAP}}}Header")
    header.append(_security_header(config))
    ET.SubElement(envelope, f"{{{SOAP}}}Body").append(body)
    return ET.tostring(envelope, encoding="utf-8", xml_declaration=True)


def _safe_service_url(config: DeviceConfig, value: str) -> str:
    parsed = urlparse(value)
    if parsed.hostname != config.host:
        raise OnvifError("Device returned a service address for a different host")
    return value


async def _soap(
    config: DeviceConfig, url: str, action: str, body: ET.Element, timeout: float = 5.0
) -> ET.Element:
    try:
        async with httpx.AsyncClient(verify=config.verify_tls, timeout=timeout) as client:
            response = await client.post(
                url,
                content=_envelope(config, body),
                headers={"Content-Type": f'application/soap+xml; charset=utf-8; action="{action}"'},
            )
        response.raise_for_status()
        root = ET.fromstring(response.content)
    except (httpx.HTTPError, ET.ParseError) as error:
        raise OnvifError(f"ONVIF device request failed: {error}") from error
    fault = root.find(f".//{{{SOAP}}}Fault")
    if fault is not None:
        reason = fault.findtext(f".//{{{SOAP}}}Text") or "Device rejected the command"
        raise OnvifError(reason)
    return root


async def discover(config: DeviceConfig) -> dict:
    request = ET.Element(f"{{{DEVICE}}}GetCapabilities")
    ET.SubElement(request, f"{{{DEVICE}}}Category").text = "All"
    root = await _soap(config, config.device_url, f"{DEVICE}/GetCapabilities", request)
    media_xaddr = root.findtext(f".//{{{SCHEMA}}}Media/{{{SCHEMA}}}XAddr")
    ptz_xaddr = root.findtext(f".//{{{SCHEMA}}}PTZ/{{{SCHEMA}}}XAddr")
    events_xaddr = root.findtext(f".//{{{SCHEMA}}}Events/{{{SCHEMA}}}XAddr")
    if not media_xaddr:
        raise OnvifError("Device did not advertise an ONVIF media service")

    profiles_request = ET.Element(f"{{{MEDIA}}}GetProfiles")
    profiles = await _soap(
        config,
        _safe_service_url(config, media_xaddr),
        f"{MEDIA}/GetProfiles",
        profiles_request,
    )
    profile = profiles.find(f".//{{{MEDIA}}}Profiles")
    profile_token = profile.get("token") if profile is not None else None
    if not profile_token:
        raise OnvifError("Device did not return a usable media profile")

    has_audio_output = profile.find(f".//{{{SCHEMA}}}AudioOutputConfiguration") is not None
    return {
        "connected": True,
        "ptz": bool(ptz_xaddr),
        "events": bool(events_xaddr),
        "audio_backchannel": has_audio_output,
        "profile_token": profile_token,
        "ptz_url": _safe_service_url(config, ptz_xaddr) if ptz_xaddr else None,
        "events_url": _safe_service_url(config, events_xaddr) if events_xaddr else None,
    }


async def move(config: DeviceConfig, pan: float, tilt: float, zoom: float) -> None:
    capabilities = await discover(config)
    if not capabilities["ptz"]:
        raise OnvifError("This device does not advertise PTZ support")
    request = ET.Element(f"{{{PTZ}}}ContinuousMove")
    ET.SubElement(request, f"{{{PTZ}}}ProfileToken").text = capabilities["profile_token"]
    velocity = ET.SubElement(request, f"{{{PTZ}}}Velocity")
    ET.SubElement(velocity, f"{{{SCHEMA}}}PanTilt", {"x": str(pan), "y": str(tilt)})
    ET.SubElement(velocity, f"{{{SCHEMA}}}Zoom", {"x": str(zoom)})
    await _soap(config, capabilities["ptz_url"], f"{PTZ}/ContinuousMove", request)


async def stop(config: DeviceConfig) -> None:
    capabilities = await discover(config)
    if not capabilities["ptz"]:
        return
    request = ET.Element(f"{{{PTZ}}}Stop")
    ET.SubElement(request, f"{{{PTZ}}}ProfileToken").text = capabilities["profile_token"]
    ET.SubElement(request, f"{{{PTZ}}}PanTilt").text = "true"
    ET.SubElement(request, f"{{{PTZ}}}Zoom").text = "true"
    await _soap(config, capabilities["ptz_url"], f"{PTZ}/Stop", request)


async def create_event_subscription(config: DeviceConfig) -> str:
    capabilities = await discover(config)
    if not capabilities["events"]:
        raise OnvifError("This device does not advertise ONVIF event support")
    request = ET.Element(f"{{{EVENTS}}}CreatePullPointSubscription")
    ET.SubElement(request, f"{{{EVENTS}}}InitialTerminationTime").text = "PT5M"
    root = await _soap(
        config,
        capabilities["events_url"],
        f"{EVENTS}/EventPortType/CreatePullPointSubscriptionRequest",
        request,
    )
    address = root.findtext(f".//{{{WSNT}}}SubscriptionReference/{{{WSA}}}Address")
    if not address:
        raise OnvifError("Device did not return a PullPoint subscription address")
    return _safe_service_url(config, address)


async def pull_events(config: DeviceConfig, subscription_url: str) -> list[dict]:
    request = ET.Element(f"{{{EVENTS}}}PullMessages")
    ET.SubElement(request, f"{{{EVENTS}}}Timeout").text = "PT10S"
    ET.SubElement(request, f"{{{EVENTS}}}MessageLimit").text = "20"
    root = await _soap(
        config,
        subscription_url,
        f"{EVENTS}/PullPointSubscription/PullMessagesRequest",
        request,
        timeout=15.0,
    )
    events = []
    for notification in root.findall(f".//{{{WSNT}}}NotificationMessage"):
        topic = notification.findtext(f"{{{WSNT}}}Topic") or "DeviceEvent"
        message = notification.find(f"{{{WSNT}}}Message")
        payload = next(iter(message), None) if message is not None else None
        properties = {
            item.get("Name", "value"): item.get("Value", "")
            for item in payload.findall(f".//{{{SCHEMA}}}SimpleItem")
        } if payload is not None else {}
        events.append({
            "topic": topic,
            "occurred_at": payload.get("UtcTime") if payload is not None else None,
            "properties": properties,
        })
    return events
