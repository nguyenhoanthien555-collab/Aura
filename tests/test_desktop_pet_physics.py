"""
Tests for YUNA Desktop Mascot: Spatial Desktop Physics & Window Collision Engine.
"""

import pytest
from avatar.desktop_physics import (
    CollisionSurface,
    DesktopPhysicsEngine,
    PhysicalRect,
    get_taskbar_surface,
    get_screen_dimensions,
)


def test_screen_dimensions():
    w, h = get_screen_dimensions()
    assert w > 0
    assert h > 0


def test_taskbar_surface_detection():
    surface = get_taskbar_surface()
    assert surface is not None
    assert surface.y > 0
    assert surface.x_max > surface.x_min
    assert surface.kind in ("taskbar", "screen_floor")


def test_physics_initialization():
    engine = DesktopPhysicsEngine(pet_width=200, pet_height=240, initial_x=500, initial_y=300)
    assert engine.x == 500.0
    assert engine.y == 300.0
    assert engine.pet_width == 200
    assert engine.pet_height == 240
    assert engine.is_grounded is True


def test_gravity_free_fall_and_landing():
    # Place mascot high in the air
    engine = DesktopPhysicsEngine(pet_width=100, pet_height=100, initial_x=500, initial_y=100)
    engine.is_grounded = False
    engine.is_falling = True
    engine.vy = 0.0

    # Custom landing floor at y=600
    floor = CollisionSurface(y=600, x_min=0, x_max=1000, kind="screen_floor", title="Floor")

    # Step simulation 0.1s
    engine.step(0.1, surfaces=[floor])
    assert engine.vy > 0  # Accelerated by gravity
    assert engine.y > 100.0
    assert engine.state_name == "fall"

    # Step until landed
    for _ in range(50):
        engine.step(0.05, surfaces=[floor])
        if engine.is_grounded:
            break

    assert engine.is_grounded is True
    assert engine.is_falling is False
    assert engine.vy == 0.0
    # Feet at 600 -> y = 600 - 100 = 500
    assert abs(engine.y - 500.0) < 1.0


def test_window_perching_and_title_bar_collision():
    engine = DesktopPhysicsEngine(pet_width=120, pet_height=150, initial_x=400, initial_y=50)
    engine.is_grounded = False
    engine.is_falling = True

    # Title bar of VS Code window at y=300, span [300, 800]
    vscode_title = CollisionSurface(y=300, x_min=300, x_max=800, kind="window_title", title="VS Code")
    taskbar = CollisionSurface(y=900, x_min=0, x_max=1920, kind="taskbar", title="Taskbar")

    # Fall down
    for _ in range(40):
        engine.step(0.05, surfaces=[vscode_title, taskbar])
        if engine.is_grounded:
            break

    # Should land on VS Code title bar, NOT the taskbar below it
    assert engine.is_grounded is True
    assert engine.is_perched is True
    assert engine.current_surface == vscode_title
    assert engine.state_name == "sit"
    assert abs(engine.y - (300 - 150)) < 1.0


def test_drag_and_drop_mechanics():
    engine = DesktopPhysicsEngine(pet_width=100, pet_height=100, initial_x=200, initial_y=200)

    # Pick up
    engine.pick_up(mouse_x=250, mouse_y=250)
    assert engine.is_dragging is True
    assert engine.is_grounded is False
    assert engine.state_name == "fall"

    # Drag to new location
    engine.drag_to(target_x=600, target_y=150)
    assert engine.x == 600
    assert engine.y == 150

    # Drop into mid-air
    engine.drop()
    assert engine.is_dragging is False
    assert engine.is_falling is True
    assert engine.vy > 0


def test_autonomous_wander_boundaries():
    floor = CollisionSurface(y=800, x_min=100, x_max=900, kind="taskbar", title="Floor")
    engine = DesktopPhysicsEngine(pet_width=100, pet_height=100, initial_x=500, initial_y=700)
    engine.current_surface = floor
    engine.is_grounded = True

    # Command wander to right boundary
    engine.walk_to(target_x=850)
    assert engine.state_name == "walk"
    assert engine.facing_direction == 1

    # Step walking
    for _ in range(20):
        engine.step(0.1, surfaces=[floor])

    # Ensure position moved right towards 850
    assert engine.x > 500.0
    # Must remain within bounds
    assert engine.x <= 900.0


def test_coordinate_transforms_with_rust():
    engine = DesktopPhysicsEngine(pet_width=100, pet_height=100, initial_x=0, initial_y=0)
    nx, ny = engine.to_normalized()
    assert nx == 0
    assert ny == 0

    # Halfway across screen
    engine.x = engine.screen_width / 2
    engine.y = engine.screen_height / 2
    nx, ny = engine.to_normalized()
    assert 490 <= nx <= 510
    assert 490 <= ny <= 510

    # Round trip
    px, py = engine.from_normalized(nx, ny)
    assert abs(px - engine.x) < 5.0
    assert abs(py - engine.y) < 5.0


def test_window_closing_causes_gravity_fall():
    engine = DesktopPhysicsEngine(pet_width=100, pet_height=100, initial_x=300, initial_y=200)
    win = CollisionSurface(y=300, x_min=200, x_max=600, kind="window_title", title="VS Code")
    taskbar = CollisionSurface(y=900, x_min=0, x_max=1920, kind="taskbar", title="Taskbar")

    engine.climb_onto(win)
    assert engine.is_perched is True
    assert engine.is_grounded is True

    # Window closed: pass only taskbar in surfaces
    for _ in range(40):
        engine.step(0.05, surfaces=[taskbar])
        if engine.is_grounded and engine.current_surface == taskbar:
            break

    # Must cleanly fall and land on taskbar floor
    assert engine.is_grounded is True
    assert engine.is_perched is False
    assert engine.current_surface == taskbar
    assert abs(engine.y - (900 - 100)) < 1.0


def test_walking_off_window_edge_causes_fall_and_landing():
    engine = DesktopPhysicsEngine(pet_width=100, pet_height=100)
    win = CollisionSurface(y=300, x_min=200, x_max=500, kind="window_title", title="VS Code")
    floor = CollisionSurface(y=900, x_min=0, x_max=1920, kind="taskbar", title="Taskbar")

    engine.climb_onto(win)
    assert engine.is_perched is True

    # Order to walk far past window edge
    engine.walk_to(1200)

    # Step simulation
    for _ in range(60):
        engine.step(0.1, surfaces=[win, floor])
        if engine.is_grounded and engine.current_surface == floor:
            break

    # Must have fallen off window and landed on floor
    assert engine.is_grounded is True
    assert engine.is_perched is False
    assert engine.current_surface == floor
    assert abs(engine.y - 800.0) < 1.0


def test_rapid_drag_bounds_clamping():
    engine = DesktopPhysicsEngine(pet_width=120, pet_height=150)
    screen_w, screen_h = engine.screen_width, engine.screen_height

    # Drag off top-left
    engine.drag_to(-400, -300)
    assert engine.x == 0.0
    assert engine.y == 0.0

    # Drag off bottom-right
    engine.drag_to(screen_w + 500, screen_h + 400)
    assert engine.x == float(screen_w - 120)
    assert engine.y == float(screen_h - 150)
