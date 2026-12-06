"""
Avatar.

A face that watches the event bus. It reacts; it never decides.

    bus -> AvatarStateMachine -> renderer (Tk window, or nothing)
"""

from avatar.state import AvatarStateMachine
from avatar.renderer import AvatarRenderer, NullRenderer
from avatar.controller import AvatarController, create_renderer
from avatar.desktop_pet import YunaDesktopPet
from avatar.desktop_physics import DesktopPhysicsEngine, CollisionSurface
from avatar.speech_bubble import MangaSpeechBubble, YunaPersonaBanter
from avatar.screen_watcher import ScreenWatcher

__all__ = [
    "AvatarStateMachine",
    "AvatarRenderer",
    "NullRenderer",
    "AvatarController",
    "create_renderer",
    "YunaDesktopPet",
    "DesktopPhysicsEngine",
    "CollisionSurface",
    "MangaSpeechBubble",
    "YunaPersonaBanter",
    "ScreenWatcher",
]

