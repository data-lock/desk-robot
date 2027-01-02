"""Original 1-bit Rocky activity loops. One set of pixels for the OLED and both web views."""
import base64
from functools import lru_cache
from io import BytesIO
from math import cos, sin, tau

import numpy as np
from PIL import Image, ImageDraw

from .drawing import xbm

FPS = 10
COUNTS = {"robot": 24, "floss": 16, "sketch": 40, "hammock": 48, "chilling": 48, "fireworks": 56}


def frame(name, i):
    image = Image.new("L", (128, 64))
    d = ImageDraw.Draw(image)

    def box(x, y, w, h, r, solid=True):
        d.rounded_rectangle((x, y, x + w - 1, y + h - 1), r, fill=255 if solid else 0, outline=255, width=2)

    def line(points, width=2, color=255):
        d.line(points, color, width, joint="curve")

    def arm(points):
        line(points, 6, 0)
        line(points, 3)
        x, y = points[-1]
        box(x - 3, y - 3, 7, 7, 3)
        d.point((x, y), 0)

    def head(x, y, gaze, blink):
        line([(x, y), (x, y - 4)])
        box(x - 2, y - 6, 5, 4, 2)
        box(x - 22, y + 8, 45, 10, 3)
        box(x - 20, y, 41, 26, 8, False)
        for cx in (x - 8, x + 8):
            if blink:
                box(cx - 5, y + 13, 11, 3, 1)
            else:
                box(cx - 5, y + 6, 11, 13, 4)
                px = cx + gaze
                d.ellipse((px - 3, y + 10, px + 2, y + 15), 0)
                d.point((px - 1, y + 11), 255)

    def torso(x, y):
        box(x - 10, y, 21, 14, 4, False)
        box(x - 5, y + 4, 11, 6, 2)
        line([(x - 2, y + 6), (x + 2, y + 6)], 2, 0)

    def spark(x, y, size):
        line([(x - size, y), (x + size, y)], 1)
        line([(x, y - size), (x, y + size)], 1)
        if size > 2:
            box(x - 1, y - 1, 3, 3, 1)

    phase = tau * i / COUNTS[name]
    if name == "fireworks":
        # A low horizon leaves the upper part of the OLED for the burst.
        for x, y in [(7, 16), (39, 8), (56, 23), (111, 6), (119, 41), (20, 4)]:
            spark(x, y, int((i + x) % 17 < 4))
        line([(3, 62), (123, 62)], 1)
        line([(99, 60), (105, 54), (109, 57), (117, 49), (127, 59)], 1)
        # Lean in with a spark, then step back and look up.
        reach = max(0, 1 - abs(i-7)/7)
        x, y = 21 + round(5*reach), 24 + round(5*reach)
        for side in (-1, 1):
            box(21 + 6*side - 4, 56, 9, 5, 2)
        box(13, 43, 17, 13, 3, False)
        box(18, 48, 7, 3, 1)
        arm([(13, 47), (8, 50), (6, 39 if 29 <= i < 48 else 54)])
        raised = 30 <= i <= 50
        hand = (39, 34) if raised else (34+round(7*reach), 51)
        arm([(29, 47), (35, 44 if raised else 49), hand])
        line([(x, y-4), (x, y)])
        box(x-1, y-6, 3, 3, 1)
        box(x-16, y+6, 33, 7, 2)
        box(x-14, y, 29, 19, 5, False)
        for eye in (x-6, x+6):
            box(eye-4, y+5, 9, 10, 3)
            py = y + (11 if i < 15 else 8)
            d.ellipse((eye, py-2, eye+3, py+1), 0)
            d.point((eye+1, py-1), 255)
        if i < 11:
            line([hand, (hand[0]+7, 53)], 1)
            spark(hand[0]+7, 53, 2+i%2)
        line([(60, 53), (60, 60)])
        line([(55, 60), (65, 60)])
        if i < 16:
            line([(60, 53), (55, 56), (48, 53)], 1)
            if i >= 7:
                spark(48 + round((i-7)*1.5), 54, 2 + i%3)
        if i < 30:
            t = max(0, (i-15)/15)
            rx, ry = 60+round(21*t*t), 44-round(30*t)
            if t:
                for k in range(1, i-14):
                    u = (k-1)/15
                    if (i-k)%3:
                        d.point((60+round(21*u*u)+(k%3)-1, 52-round(30*u)), 255)
                spark(rx, ry+9, 2+i%3)
            d.polygon([(rx-5,ry-3),(rx,ry-10),(rx+5,ry-3)], 255)
            box(rx-3, ry-1, 7, 9, 1)
            line([(rx-2, ry+4), (rx+2, ry+1)], 2, 0)
            for side in (-1,1):
                line([(rx+3*side,ry+4),(rx+6*side,ry+8)], 2)
        for cx, cy, born, radius, rays in [(81, 14, 30, 27, 24), (51, 17, 36, 15, 13), (108, 25, 39, 16, 15)]:
            age = i-born
            if not 0 <= age < 17:
                continue
            if age < 4:
                spark(cx, cy, 5-age)
            for k in range(rays):
                angle = tau*k/rays + born
                if age > 11 and (k+age)%3 == 0:
                    continue
                def particle(t):
                    r = radius*(1-(1-t/18)**3)*(1 if k%2 else .68)
                    return round(cx+r*cos(angle)), round(cy+r*sin(angle)+.086*t*t)
                line([particle(max(0, age-4)), particle(age)], 1)
                if 4 < age < 13:
                    d.point(particle(age-5), 255)
                if (age+k)%7 == 0:
                    spark(*particle(age), 1)
    elif name == "chilling":
        # Raise the tumbler, pause for a sip, then settle it back on the counter.
        lift = (1 - cos(tau * min(1, max(0, (i - 4) / 12)) / 2)) / 2
        if i >= 28:
            lift = (1 + cos(tau * min(1, (i - 28) / 12) / 2)) / 2
        x, y = 39 + round(5 * lift), 13 + round(2 * lift)
        cx, rim = 91 - round(8 * lift), 29 - round(8 * lift)
        line([(8, 60), (119, 60)])
        torso(41, 43)
        arm([(30, 47), (21, 54), (30, 55)])
        arm([(52, 48), (62, 55), (cx-15, rim+17)])
        head(x, y, 2 if i < 32 else 0, 17 <= i <= 27 or i == 43)
        # Bent straw meets the little mouth only while the glass is raised.
        tip = cx - 36
        line([(tip, rim+15), (cx-21, rim+15), (cx-9, rim-7), (cx-3, rim+6)], 4, 0)
        line([(tip, rim+15), (cx-21, rim+15), (cx-9, rim-7), (cx-3, rim+6)])
        if 15 <= i <= 29:
            box(x-2, y+20, 6, 3, 1)
        else:
            line([(x-3, y+20), (x, y+22), (x+3, y+20)], 1)
        # Citrus wheel behind the rim.
        ox, oy = cx+13, rim-2
        d.ellipse((ox-8, oy-8, ox+8, oy+8), 0, 255, 2)
        for angle in range(6):
            line([(ox, oy), (ox+round(6*cos(angle*tau/6)), oy+round(6*sin(angle*tau/6)))], 1)
        d.polygon([(cx-15,rim), (cx+15,rim), (cx+12,rim+29), (cx-12,rim+29)], 0, 255, 2)
        d.polygon([(cx-12,rim+8), (cx+12,rim+8), (cx+9,rim+26), (cx-9,rim+26)], 255)
        for dx, dy, tilt in [(-6, 9, 1), (6, 8, -1), (0, 19, -1)]:
            a, b = cx+dx, rim+dy+round(sin(phase*2+dx/4))
            corners = [(a-3-tilt,b-3+tilt), (a+3-tilt,b-3-tilt),
                       (a+3+tilt,b+3-tilt), (a-3+tilt,b+3+tilt)]
            d.polygon(corners, 0)
            line(corners + corners[:1], 3, 0)
            line(corners + corners[:1], 1, 255)
            line([(a-1,b-1), (a,b-1)], 1)
        for dx in (-7, 7):
            d.point((cx+dx, rim+24-((i+dx) % 12)), 0)
        spark(12, 19, 3+round(sin(phase)))
        spark(109, 9, 2+round(cos(phase)))
    elif name == "hammock":
        sway = round(4 * sin(phase))
        bob = round(1.5 * cos(2 * phase))
        for side in (-1, 1):
            def palm(points, width=2, color=255):
                line([(x if side < 0 else 127-x, y) for x, y in points], width, color)

            palm([(9, 58), (14, 42), (17, 26), (17, 14)], 5)
            for x, y in [(11, 51), (13, 44), (15, 36), (16, 29), (17, 21)]:
                palm([(x-2, y), (x, y+1)], 1, 0)
            palm([(1, 60), (9, 58), (22, 60)])
            palm([(7, 58), (3, 53), (8, 55)])
            palm([(12, 57), (18, 53)], 2)
            breeze = round(sin(phase + side))
            for dx, dy, rise in [(-16, 2, 7), (-10, -10, 10), (13, -9, 12),
                                 (20, 1, 8), (13, 10, 2), (-12, 10, 2)]:
                palm([(17, 14), (17+dx//2, 14-rise), (17+dx, 14+dy+breeze)], 2)
                palm([(17, 15), (17+dx//2, 16-rise)], 2)
        spark(88, 8, 2 + round(sin(phase)))
        spark(39, 5, 1)
        x, y = 55 + sway, 15 + bob
        torso(x+16, y+23)
        head(x, y, round(sin(phase)), 15 <= i <= 25)
        for dx, dy in [(27, 21), (36, 18)]:
            box(x+dx, y+dy+round(sin(2*phase)), 8, 12, 3, False)
        # Two curves share fixed knots while the fabric's low point swings.
        def edge(depth):
            return [(17 + round(93*t + sway*4*t*(1-t)),
                     30 + round((depth+bob)*4*t*(1-t))) for t in (k/64 for k in range(65))]
        top, bottom = edge(15), edge(26)
        d.polygon(top + bottom[::-1], 255)
        line(top, 2)
        line(edge(19)[9:-9], 2, 0)
        inner, outer = edge(21), edge(24)
        for k in range(14, 54, 4):
            line([inner[k], outer[k-2]], 1, 0)
        for knot in (17, 110):
            box(knot-4, 28, 9, 4, 1)
    elif name == "sketch":
        # The pencil follows the actual strokes of the self portrait.
        box(70, 5, 48, 51, 4, False)
        line([(94, 56), (94, 62)])
        line([(82, 62), (106, 62)])
        paths = [[(81, 24), (81, 17), (84, 14), (104, 14), (107, 17), (107, 26),
                  (104, 29), (84, 29), (81, 26), (81, 24)], [(94, 14), (94, 10), (96, 10)],
                 [(88, 20), (88, 24)], [(99, 20), (99, 24)],
                 [(88, 32), (100, 32), (100, 41), (88, 41), (88, 32)],
                 [(88, 34), (83, 37), (78, 32)], [(100, 34), (106, 37), (110, 31)],
                 [(91, 42), (90, 47), (86, 47)], [(97, 42), (98, 47), (102, 47)]]
        segments = [(a, b) for path in paths for a, b in zip(path, path[1:])]
        for a, b in segments[:i + 1]:
            line([a, b])
        tx, ty = b if i < len(segments) else (72, 49)
        y = 16 + round(2 * sin(phase * 2))
        torso(37, 43)
        box(23, 58, 12, 5, 2)
        box(40, 58, 12, 5, 2)
        arm([(26, 46), (19, 52), (16, 45)])
        head(38, y, 2, i == 30)
        if i >= len(segments):
            spark(61, 13, 2 + i % 3)
        # Long artist's pencil angled back towards the hand.
        gx, gy = tx - 37, min(55, ty + 13)
        line([(gx - 8, gy + 3), (tx, ty)], 5, 0)
        line([(gx - 8, gy + 3), (tx - 4, ty + 1)], 3)
        line([(tx - 4, ty + 1), (tx, ty)], 1)
        arm([(47, 47), (53, 53), (gx, gy)])
    else:
        floss = name == "floss"
        wave = sin(phase * 2)
        x = 64 + round((4 if floss else 6) * wave)
        hip = 64 - round(7 * wave) if floss else x
        y = 7 + round(2 * abs(wave))
        for s in (-1, 1):
            foot = 64 + s * 12
            line([(hip + s * 5, y + 40), (foot, 55), (foot, 60)], 3)
            box(foot - 5, 59, 11, 5, 2)
        if floss:
            for s in (-1, 1):
                if s * cos(phase) < 0:
                    arm([(hip + 9*s, 39), (hip + 16*s + round(10*wave), 46),
                         (hip + 18*s + round(25*wave), 54)])
        torso(hip, y + 27)
        head(x, y, round(2 * wave), i == 7)
        for s in (-1, 1):
            start = (hip + 10*s, y + 31)
            if floss:
                if s * cos(phase) >= 0:
                    arm([start, (hip + 16*s + round(10*wave), 46), (hip + 18*s + round(25*wave), 54)])
            else:
                # Right-angle elbows, with a staccato stop on each beat.
                pose = (i // 3 + (4 if s < 0 else 0)) % 8
                dx, dy = [(0,-16),(0,-16),(14,0),(0,13),(0,13),(14,0),(0,-16),(0,-16)][pose]
                ex, ey = x + 25*s, y + 31 - (6 if pose in (1, 2, 5, 6) else 0)
                arm([start, (ex, ey), (ex + dx*s, ey + dy)])
        for k, s in enumerate((-1, 1)):
            spark(64 + s * 48, 12 + k * 6, 2 + (i // 2 + k * 2) % 4)
            if i // 4 % 2 == k:
                for j in (0, 5):
                    line([(64 + s*(47+j), 37), (64 + s*(49+j), 42)], 1)
    return image


@lru_cache(maxsize=None)
def clip(name):
    frames = [frame(name, i) for i in range(COUNTS[name])]
    strip = Image.new("L", (128, 64 * len(frames)))
    for i, img in enumerate(frames):
        strip.paste(img, (0, 64*i))
    png = BytesIO()
    strip.convert("1").save(png, "PNG")
    return [xbm(np.asarray(img)) for img in frames], base64.b64encode(png.getvalue()).decode()
