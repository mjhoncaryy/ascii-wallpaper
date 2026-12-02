import argparse
import random
import struct
from ctypes import (
    POINTER, byref, c_int, c_uint32, c_void_p, c_wchar_p, create_string_buffer,
    memset, string_at, windll,
)
from functools import lru_cache
from math import atan2, ceil, cos, floor, hypot, pi, sin, sqrt, tau
from pathlib import Path

from wallpaper_media import CLOCK_HZ, write_apng
from wallpaper_video import write_mp4


WIDTH = 1920
HEIGHT = 1080
CELL_W = 10
CELL_H = 15
COLS = WIDTH // CELL_W
ROWS = HEIGHT // CELL_H
FPS = 30
LOOP_SECONDS = 20
BACKGROUND = bytes((9, 4, 2, 0))
STRIDE = WIDTH * 4
SKIN = ".,:;-=+xvcoO0Q8BX%#&@"
CREDIT = "made by @mjhoncaryy"
CREDIT_COLUMN = COLS - len(CREDIT) - 4
CREDIT_ROW = ROWS - 5
GLYPHS = SKIN + "|/\\_~+*-()<>" + CREDIT

# The shorter, outer arms turn upward while the long front arms fan downward.
ARM_TIPS = (
    (-32, 10), (-32, 23), (-22, 31), (-8, 36),
    (8, 35), (22, 31), (32, 22), (32, 11),
)
PALETTES = (
    ((50, 221, 246), (129, 76, 249), (255, 174, 84)),
    ((98, 172, 255), (243, 66, 171), (255, 204, 121)),
    ((80, 235, 176), (64, 106, 255), (255, 121, 155)),
    ((55, 203, 252), (183, 87, 252), (255, 196, 104)),
)
FISH_OFFSETS = (
    (0, 0), (-7, -4), (-13, 1), (8, 2), (14, -3), (-2, 5),
    (4, -5), (-9, 6), (19, 2), (-18, -1), (11, 7),
)
MIRROR = str.maketrans("<>()", "><)(")
KELP = (
    (8, 27, -1, (39, 187, 157)), (28, 22, 1, (84, 223, 164)),
    (51, 15, -1, (55, 163, 174)), (143, 15, 1, (47, 196, 156)),
    (165, 21, -1, (108, 218, 157)), (191, 26, -1, (48, 179, 187)),
)
CORALS = (
    (17, 16, 2.5, (241, 101, 152)), (40, 20, 2.6, (174, 118, 255)),
    (61, 9, 1.65, (255, 178, 111)), (132, 10, 1.7, (181, 130, 251)),
    (154, 19, 2.8, (245, 106, 145)), (177, 15, 2.05, (239, 166, 112)),
)


def glyph_masks():
    gdi = windll.gdi32
    gdi.CreateCompatibleDC.argtypes = [c_void_p]
    gdi.CreateCompatibleDC.restype = c_void_p
    gdi.CreateDIBSection.argtypes = [c_void_p, c_void_p, c_uint32, POINTER(c_void_p), c_void_p, c_uint32]
    gdi.CreateDIBSection.restype = c_void_p
    gdi.CreateFontW.argtypes = [c_int] * 13 + [c_wchar_p]
    gdi.CreateFontW.restype = c_void_p
    gdi.SelectObject.argtypes = [c_void_p, c_void_p]
    gdi.SelectObject.restype = c_void_p
    gdi.DeleteObject.argtypes = [c_void_p]
    gdi.DeleteDC.argtypes = [c_void_p]
    gdi.SetTextColor.argtypes = [c_void_p, c_uint32]
    gdi.SetBkColor.argtypes = [c_void_p, c_uint32]
    gdi.TextOutW.argtypes = [c_void_p, c_int, c_int, c_wchar_p, c_int]

    info = create_string_buffer(struct.pack("<IiiHHIIiiII", 40, CELL_W, -CELL_H, 1, 32, 0, 0, 0, 0, 0, 0))
    address = c_void_p()
    dc = gdi.CreateCompatibleDC(None)
    if not dc:
        raise OSError("Could not create the glyph drawing context")
    bitmap = gdi.CreateDIBSection(dc, info, 0, byref(address), None, 0)
    font = gdi.CreateFontW(-CELL_H, 0, 0, 0, 500, 0, 0, 0, 1, 0, 0, 4, 1, "Consolas")
    if not bitmap or not font:
        for handle in (bitmap, font):
            if handle:
                gdi.DeleteObject(handle)
        gdi.DeleteDC(dc)
        raise OSError("Could not create the Consolas glyph atlas")

    old_bitmap = gdi.SelectObject(dc, bitmap)
    old_font = gdi.SelectObject(dc, font)
    gdi.SetTextColor(dc, 0xFFFFFF)
    gdi.SetBkColor(dc, 0)
    masks = {}
    try:
        for character in dict.fromkeys(GLYPHS):
            size = CELL_W * CELL_H * 4
            memset(address, 0, size)
            if not gdi.TextOutW(dc, 0, -1, character, 1):
                raise OSError(f"Could not rasterize {character!r}")
            gdi.GdiFlush()
            pixels = string_at(address, size)[::4]
            lit = []
            for y in range(CELL_H):
                for x in range(CELL_W):
                    index = y * CELL_W + x
                    halo = max(
                        pixels[ny * CELL_W + nx]
                        for ny in range(max(0, y - 1), min(CELL_H, y + 2))
                        for nx in range(max(0, x - 1), min(CELL_W, x + 2))
                    )
                    lit.append(max(pixels[index], halo // 7))
            masks[character] = bytes(lit)
    finally:
        gdi.SelectObject(dc, old_font)
        gdi.SelectObject(dc, old_bitmap)
        gdi.DeleteObject(font)
        gdi.DeleteObject(bitmap)
        gdi.DeleteDC(dc)
    return masks


def mix(a, b, weight):
    return tuple(left + (right - left) * weight for left, right in zip(a, b))


def ink(color, light):
    return tuple(min(255, int(channel * light + 4) // 8 * 8) for channel in color)


def noise(x, y):
    value = (x * 374761393 + y * 668265263) & 0xFFFFFFFF
    return ((value ^ (value >> 13)) * 1274126177 & 0xFFFF) / 65535


def paint(cells, x, y, depth, character, color):
    if 0 <= x < COLS and 0 <= y < ROWS:
        key = y * COLS + x
        previous = cells.get(key)
        if previous is None or depth > previous[0]:
            cells[key] = (depth, character, color)


def make_particles():
    rng = random.Random(21)
    return [
        (rng.randrange(COLS), rng.randrange(ROWS), rng.random() * tau, rng.random())
        for _ in range(2 * COLS)
    ]


def draw_water(cells, phase, particles):
    for x0, y0, offset, size in particles:
        x = round(x0 + 2 * sin(phase + offset)) % COLS
        y = round(y0 + 2.8 * cos(phase + offset)) % ROWS
        twinkle = (0.5 + 0.5 * sin(3 * phase + offset)) ** 2
        character = "*" if size > 0.965 else "+" if size > 0.85 else "."
        paint(cells, x, y, 0, character, ink((88, 131, 169), 0.10 + 0.25 * size * twinkle))


def rising_stroke(dx):
    return "/" if dx > 0 else "\\" if dx < 0 else "|"


def draw_reef(cells, phase):
    for x in range(COLS):
        side = max(0, abs(x - COLS / 2) - 34) / 62
        bottom = ROWS - 2 - round(side * (2.4 + 1.4 * sin(x * 0.37)))
        for y in range(bottom, ROWS):
            grain = noise(x, y)
            character = ".:o%*"[int(4.99 * grain)]
            color = (75, 134, 146) if noise(x, 8) > 0.42 else (152, 100, 124)
            paint(cells, x, y, 0.6, character, ink(color, 0.19 + 0.43 * grain * side))

    for root, height, lean, color in KELP:
        previous = root
        for level in range(height + 1):
            span = level / height
            y = ROWS - 1 - level
            sway = 4.0 * lean + 3.4 * sin(phase + root * 0.04 - span * 2.8)
            x = round(root + sway * span ** 1.55)
            shade = ink(color, 0.35 + 0.36 * span)
            paint(cells, x, y, 1.0, rising_stroke(x - previous), shade)
            previous = x
            if level < 3 or level % 3:
                continue
            direction = 1 if level % 2 else -1
            reach = max(2, round((5.3 - 3.3 * span) + sin(phase + root + level)))
            for step in range(1, reach + 1):
                blade = rising_stroke(direction) if step == 1 else "~" if step != reach else "."
                leaf = ink(color, (0.50 + 0.33 * span) * (1 - 0.33 * step / reach))
                paint(cells, x + direction * step, y - (step + 1) // 3, 0.95, blade, leaf)

    for root, height, reach, color in CORALS:
        for branch in range(-3, 4):
            length = height - 2 * abs(branch) + (branch % 2)
            previous = root
            for level in range(length + 1):
                span = level / length
                y = ROWS - 2 - level
                sway = 0.7 * sin(phase + root * 0.11 + branch)
                x = round(root + (branch * reach + sway) * span ** 1.45)
                if level == length:
                    glow = 0.73 + 0.18 * sin(2 * phase + root * 0.13 + branch)
                    shade = ink(mix(color, (255, 229, 209), 0.42), glow)
                    paint(cells, x, y, 1.17, "*" if branch % 2 else "+", shade)
                else:
                    shade = ink(color, 0.37 + 0.42 * span)
                    paint(cells, x, y, 1.1, rising_stroke(x - previous), shade)
                    if level % 3 == 2:
                        side = -1 if branch < 0 else 1
                        paint(cells, x + side, y - 1, 1.04, ":", ink(color, 0.26 + 0.31 * span))
                previous = x


def draw_schools(cells, phase):
    schools = ((30, 20, 0.5, (115, 234, 224)), (156, 31, 2.7, (251, 173, 117)))
    for cx, cy, offset, color in schools:
        heading = phase + offset
        for index, (dx, dy) in enumerate(FISH_OFFSETS):
            wake = index * 0.42
            x = round(cx + dx + 8.2 * sin(heading) + 1.6 * sin(2 * phase + wake))
            y = round(cy + dy + 3.1 * cos(heading) + 1.4 * sin(phase + wake))
            fish = "><(o>" if index in (0, 4) else "><o>" if index % 3 == 0 else "><>"
            if cos(heading) < 0:
                fish = fish[::-1].translate(MIRROR)
            shine = 0.61 + 0.22 * sin(phase + wake * 1.7) + 0.10 * (index == 0)
            for step, character in enumerate(fish):
                tint = mix(color, (226, 246, 255), 0.45) if character == "o" else color
                paint(cells, x + step - len(fish) // 2, y, 1.5, character, ink(tint, shine))


def draw_jellies(cells, phase):
    jellies = (
        (24, 37, 6, 0.4, (122, 192, 255)),
        (158, 13, 7, 2.1, (221, 130, 254)),
        (136, 42, 4, 4.5, (113, 235, 196)),
    )
    for cx, cy, radius, offset, color in jellies:
        x = cx + round(3.8 * sin(phase + offset))
        y = cy + round(2.1 * cos(phase + offset))
        pulse = 0.5 + 0.5 * cos(3 * phase + offset)
        width = radius - round(1.5 * pulse)
        for dx in range(-width, width + 1):
            u = dx / width
            arc = round((2.7 + pulse) * sqrt(1 - u * u))
            shell = "/" if u < -0.56 else "\\" if u > 0.56 else "-"
            paint(cells, x + dx, y - arc, 1.65, shell, ink(color, 0.66 + 0.19 * pulse))
            paint(cells, x + dx, y, 1.6, "~" if dx % 2 else ".", ink(color, 0.45 + 0.18 * pulse))
            if arc >= 3 and dx % 2 == 0:
                paint(cells, x + dx, y - 1, 1.6, "+", ink(color, 0.44 + 0.19 * pulse))
        for strand in range(5):
            base = (strand - 2) * width / 2.4
            length = 4 + (strand % 3)
            for row in range(1, length + 1):
                wave = sin(3 * phase + offset + strand * 1.25 - 0.92 * row)
                dx = round(base + wave * row * 0.22)
                glyph = ")" if wave > 0.40 else "(" if wave < -0.40 else "|"
                paint(cells, x + dx, y + row, 1.55, glyph, ink(color, 0.62 - 0.055 * row + 0.10 * pulse))


def draw_bubbles(cells, phase):
    time = phase / tau
    for stream, base in enumerate((15, 46, 144, 175)):
        for index in range(8):
            travel = (time * (2 + index % 2) + index * 0.231 + stream * 0.19) % 1
            shine = sin(pi * travel) ** 2
            if shine < 0.045:
                continue
            x = round(base + (index % 4 - 1.5) * 2.2 + 3.7 * sin(phase + 5 * travel + index))
            y = ROWS - 3 - round((28 + index * 4) * travel)
            color = (142, 211, 224) if stream % 2 == 0 else (172, 192, 244)
            glyph = "O" if index == 4 else "o" if index % 3 else "."
            paint(cells, x, y, 1.75, glyph, ink(color, 0.61 * shine))
            if index == 4:
                paint(cells, x - 1, y - 1, 1.74, ".", ink(color, 0.43 * shine))


def arm_curve(index, cx, cy, phase):
    reach_x, reach_y = ARM_TIPS[index]
    direction = -1 if reach_x < 0 else 1
    side = (index - 3.5) / 3.5
    tide = 2 * phase + side * 1.8 + index * 0.72
    base_x, base_y = cx + 8.8 * side, cy + 5.8 - 0.7 * abs(side)
    tip_x = cx + reach_x * (0.95 + 0.09 * sin(tide)) + 2.2 * sin(phase)
    tip_y = base_y + reach_y + 2.4 * cos(tide)
    control_x = base_x + 4.5 * side - 2.0 * cos(tide)
    approach_x = tip_x - direction * (8.0 - 3.3 * abs(side))
    approach_y = tip_y - 5.0 - 3.0 * sin(tide)
    points = []
    for sample in range(61):
        s = sample / 60
        if s <= 0.78:
            u = s / 0.78
            v = 1 - u
            x = v ** 3 * base_x + 3 * v * v * u * control_x + 3 * v * u * u * approach_x + u ** 3 * tip_x
            y = v ** 3 * base_y + 3 * v * v * u * (base_y + 9) + 3 * v * u * u * approach_y + u ** 3 * tip_y
            x += 2.4 * sin(u * tau - tide) * sin(u * pi) ** 2
            y += 1.1 * cos(u * tau - tide) * sin(u * pi) ** 2
        else:
            u = (s - 0.78) / 0.22
            tangent = atan2((tip_y - approach_y) * CELL_H / CELL_W, tip_x - approach_x)
            radius = 3.2 + 0.7 * sin(tide) + 0.8 * abs(side)
            turn = direction * (3.1 + 1.0 * sin(tide))
            heading = tangent - direction * pi / 2
            curl = radius * (1 - 0.42 * u)
            x = tip_x + cos(heading + turn * u) * curl - cos(heading) * radius
            y = tip_y + (sin(heading + turn * u) * curl - sin(heading) * radius) * CELL_W / CELL_H
        points.append((x, y))
    return points


def draw_arm(cells, index, points, phase, palette):
    cool, shadow, accent = palette
    if index % 4 in (1, 2):
        accent = mix(accent, (247, 96, 192), 0.56)
    samples = {}
    for step, (x, y) in enumerate(points):
        s = step / (len(points) - 1)
        radius = 0.52 + (3.75 - abs(index - 3.5) * 0.27) * (1 - s) ** 1.10
        x2, y2 = points[min(len(points) - 1, step + 1)]
        x1, y1 = points[max(0, step - 1)]
        dx, dy = x2 - x1, (y2 - y1) * CELL_H / CELL_W
        for row in range(max(0, floor(y - radius)), min(ROWS, ceil(y + radius) + 1)):
            for col in range(max(0, floor(x - radius)), min(COLS, ceil(x + radius) + 1)):
                nx, ny = col - x, (row - y) * CELL_H / CELL_W
                distance = (nx * nx + ny * ny) / (radius * radius)
                previous = samples.get((col, row))
                if distance <= 1 and (previous is None or distance < previous[0]):
                    cross = (dx * ny - dy * nx) / max(hypot(dx, dy) * radius, 0.01)
                    samples[col, row] = (distance, cross, s, dx, dy)

    depth = 3 + (3.5 - abs(index - 3.5)) * 0.17
    for (x, y), (distance, cross, s, dx, dy) in samples.items():
        upper = 0.5 + 0.5 * cross
        shimmer = 0.5 + 0.5 * sin(12 * s - 2 * phase + index * 0.8)
        rib = (0.5 + 0.5 * cos(66 * s - 2.2 * cross + index * 0.8)) ** 5
        strength = 0.32 + 0.38 * (1 - distance) + 0.19 * upper + 0.14 * shimmer - 0.15 * s
        color = mix(shadow, cool, 0.30 + 0.43 * upper + 0.20 * shimmer)
        color = mix(color, accent, (0.16 + 0.43 * rib) * (1 - upper * 0.65))
        if distance > 0.54 or s > 0.75:
            if abs(dy) > 2.4 * abs(dx):
                character = "|"
            elif abs(dx) > 2.4 * abs(dy):
                character = "_" if dy >= 0 else "~"
            else:
                character = "\\" if dx * dy > 0 else "/"
        elif rib > 0.56:
            character = "=" if s < 0.44 else "+"
        else:
            density = 0.29 + 0.37 * shimmer + 0.23 * noise(x, y)
            character = SKIN[int(density * (len(SKIN) - 1))]

        underside = -cross if index < len(ARM_TIPS) // 2 else cross
        sucker = s * (12 + (index % 3))
        if 0.13 < s < 0.83 and 0.12 < underside < 0.86 and abs(sucker - round(sucker)) < 0.24:
            character = "O" if s < 0.52 else "o"
            color = mix(accent, (255, 237, 212), 0.28 + 0.24 * shimmer)
            strength = 0.71 + 0.22 * shimmer
        paint(cells, x, y, depth, character, ink(color, strength))


def draw_head(cells, cx, cy, phase, palette):
    cool, shadow, accent = palette
    ring_colors = (accent, (247, 112, 219), cool, cool, (231, 172, 255))
    pulse = sin(4 * phase)
    width = 17.0 + 1.1 * pulse
    height = 10.8 - 0.45 * pulse
    turn = 0.32 * sin(2 * phase)
    for y in range(floor(cy - height), ceil(cy + height) + 1):
        v = (y - cy) / height
        latitude = (v + 1) * 4.7
        band = floor(latitude)
        center_y = latitude % 1 - 0.5
        for x in range(floor(cx - width - 2), ceil(cx + width + 2) + 1):
            u = (x - cx - 1.2 * v * sin(phase)) / (width * (0.96 - 0.16 * v))
            radius = u * u + v * v
            if radius > 1:
                continue
            z = sqrt(1 - radius)
            light = max(0, -0.46 * u - 0.45 * v + 0.77 * z)
            angle = atan2(u, z) + turn
            longitude = angle * 2.32 + 0.5 * (band % 2)
            center_x = longitude % 1 - 0.5
            distance = hypot(2 * center_x, 1.78 * center_y)
            ring = max(0, 1 - 3.15 * abs(distance - 0.52))
            curve = 0.5 + 0.5 * sin(5.3 * angle + 8.1 * v)
            texture = noise(x - round(cx), y - round(cy))
            color = mix(shadow, cool, 0.18 + 0.58 * curve)
            strength = 0.23 + 0.56 * light + 0.14 * curve
            density = min(1, 0.19 + 0.55 * strength + 0.20 * texture)
            character = SKIN[int(density * (len(SKIN) - 1))]

            if ring > 0.49 and z > 0.28:
                tile = (floor(longitude) + 2 * band) % len(ring_colors)
                color = mix(color, ring_colors[tile], ring * 0.86)
                character = "O" if ring > 0.79 else "o" if ring > 0.61 else ":"
                strength = min(1.08, 0.39 + 0.42 * light + 0.27 * ring)
            elif distance < 0.25:
                character = "*" if curve > 0.5 else "+"
                color = mix(color, (213, 245, 255), 0.45 + 0.25 * curve)
            if radius > 0.94:
                character = "(" if u < -0.52 else ")" if u > 0.52 else "-"
                color = mix(color, cool, 0.36 + 0.23 * light)
                strength *= 0.85
            paint(cells, x, y, 7 + z, character, ink(color, strength))

    for side in (-1, 1):
        ex = cx + side * 7.3 + 4.5 * turn
        ey = cy + 3.8 + side * turn * 0.8
        for y in range(floor(ey - 2.2), ceil(ey + 2.2) + 1):
            for x in range(floor(ex - 4), ceil(ex + 4) + 1):
                u, v = (x - ex) / 3.7, (y - ey) / 2.1
                if u * u + v * v > 1:
                    continue
                if abs(v) < 0.37 and abs(u - turn * 0.6) < 0.71:
                    character, shade = "-", (16, 24, 40)
                elif u < -0.3 and -0.65 < v < 0:
                    character, shade = "*", (232, 248, 255)
                else:
                    character = "(" if u < -0.72 else ")" if u > 0.72 else "O" if v < 0 else "o"
                    shade = ink(mix(accent, (249, 234, 185), 0.45), 0.89 - v * 0.25)
                paint(cells, x, y, 10, character, shade)


def scene(phase, particles):
    phase %= tau
    cells = {}
    draw_water(cells, phase, particles)
    draw_reef(cells, phase)
    draw_schools(cells, phase)
    draw_jellies(cells, phase)
    draw_bubbles(cells, phase)
    position = phase / tau * len(PALETTES)
    index = floor(position)
    transition = position - index
    weight = (1 - cos(transition * pi)) / 2
    palette = tuple(mix(a, b, weight) for a, b in zip(PALETTES[index], PALETTES[(index + 1) % len(PALETTES)]))
    cx, cy = (COLS - 1) / 2 + 4.2 * sin(phase), 20 + 2.5 * cos(2 * phase)
    for arm in range(len(ARM_TIPS)):
        draw_arm(cells, arm, arm_curve(arm, cx, cy, phase), phase, palette)
    draw_head(cells, cx, cy, phase, palette)
    for offset, character in enumerate(CREDIT):
        paint(cells, CREDIT_COLUMN + offset, CREDIT_ROW, 20, character, (150, 174, 194))
    return cells


def frames():
    masks = glyph_masks()
    particles = make_particles()
    background = BACKGROUND * (WIDTH * HEIGHT)

    @lru_cache(maxsize=8192)
    def sprite(character, color):
        r, g, b = color
        pixels = bytearray()
        for opacity in masks[character]:
            pixels.extend((9 + (b - 9) * opacity // 255, 4 + (g - 4) * opacity // 255, 2 + (r - 2) * opacity // 255, 0))
        return tuple(pixels[offset:offset + CELL_W * 4] for offset in range(0, len(pixels), CELL_W * 4))

    count = FPS * LOOP_SECONDS
    for frame in range(count):
        cells = scene(tau * frame / count, particles)
        image = bytearray(background)
        for position, (_, character, color) in cells.items():
            y, x = divmod(position, COLS)
            offset = y * CELL_H * STRIDE + x * CELL_W * 4
            for row in sprite(character, color):
                image[offset:offset + CELL_W * 4] = row
                offset += STRIDE
        timestamp = round(frame * CLOCK_HZ / FPS)
        duration = round((frame + 1) * CLOCK_HZ / FPS) - timestamp
        yield timestamp, duration, [image[offset:offset + STRIDE] for offset in range(0, len(image), STRIDE)]


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Render a looping octopus made from ASCII characters.")
    parser.add_argument("--output", type=Path, default=Path(__file__).with_suffix(".png"), help="Output .png or .mp4")
    output = parser.parse_args().output
    match output.suffix.lower():
        case ".png":
            write_apng(frames(), output, width=WIDTH, height=HEIGHT)
        case ".mp4":
            write_mp4(frames(), output, width=WIDTH, height=HEIGHT, fps=FPS)
        case _:
            parser.error("Output must end in .png or .mp4")
