# -*- coding: utf-8 -*-
# Copyright 2026 belong ihcyna (Labubu) <phucnggo29@gmail.com>.
# Pure-Python pygame.Rect geometry implementation.
# Supports Android and iOS.

class Rect:
    __slots__ = ("x", "y", "width", "height")

    def __init__(self, *args):
        if len(args) == 1:
            a = args[0]
            if isinstance(a, Rect):
                self.x, self.y, self.width, self.height = a.x, a.y, a.width, a.height
            elif len(a) == 4:
                self.x, self.y, self.width, self.height = int(a[0]), int(a[1]), int(a[2]), int(a[3])
            elif len(a) == 2:
                self.x, self.y = int(a[0][0]), int(a[0][1])
                self.width, self.height = int(a[1][0]), int(a[1][1])
            else:
                raise TypeError("Invalid Rect argument")
        elif len(args) == 2:
            self.x, self.y = int(args[0][0]), int(args[0][1])
            self.width, self.height = int(args[1][0]), int(args[1][1])
        elif len(args) == 4:
            self.x, self.y, self.width, self.height = int(args[0]), int(args[1]), int(args[2]), int(args[3])
        else:
            raise TypeError("Rect expects 1, 2, or 4 arguments")

    @property
    def w(self):
        return self.width

    @w.setter
    def w(self, val):
        self.width = int(val)

    @property
    def h(self):
        return self.height

    @h.setter
    def h(self, val):
        self.height = int(val)

    @property
    def left(self):
        return self.x

    @left.setter
    def left(self, val):
        self.x = int(val)

    @property
    def top(self):
        return self.y

    @top.setter
    def top(self, val):
        self.y = int(val)

    @property
    def right(self):
        return self.x + self.width

    @right.setter
    def right(self, val):
        self.x = int(val) - self.width

    @property
    def bottom(self):
        return self.y + self.height

    @bottom.setter
    def bottom(self, val):
        self.y = int(val) - self.height

    @property
    def centerx(self):
        return self.x + self.width // 2

    @centerx.setter
    def centerx(self, val):
        self.x = int(val) - self.width // 2

    @property
    def centery(self):
        return self.y + self.height // 2

    @centery.setter
    def centery(self, val):
        self.y = int(val) - self.height // 2

    @property
    def center(self):
        return (self.centerx, self.centery)

    @center.setter
    def center(self, val):
        self.centerx, self.centery = int(val[0]), int(val[1])

    @property
    def topleft(self):
        return (self.x, self.y)

    @topleft.setter
    def topleft(self, val):
        self.x, self.y = int(val[0]), int(val[1])

    @property
    def topright(self):
        return (self.right, self.y)

    @topright.setter
    def topright(self, val):
        self.right, self.y = int(val[0]), int(val[1])

    @property
    def bottomleft(self):
        return (self.x, self.bottom)

    @bottomleft.setter
    def bottomleft(self, val):
        self.x, self.bottom = int(val[0]), int(val[1])

    @property
    def bottomright(self):
        return (self.right, self.bottom)

    @bottomright.setter
    def bottomright(self, val):
        self.right, self.bottom = int(val[0]), int(val[1])

    @property
    def midtop(self):
        return (self.centerx, self.y)

    @midtop.setter
    def midtop(self, val):
        self.centerx, self.y = int(val[0]), int(val[1])

    @property
    def midbottom(self):
        return (self.centerx, self.bottom)

    @midbottom.setter
    def midbottom(self, val):
        self.centerx, self.bottom = int(val[0]), int(val[1])

    @property
    def midleft(self):
        return (self.x, self.centery)

    @midleft.setter
    def midleft(self, val):
        self.x, self.centery = int(val[0]), int(val[1])

    @property
    def midright(self):
        return (self.right, self.centery)

    @midright.setter
    def midright(self, val):
        self.right, self.centery = int(val[0]), int(val[1])

    @property
    def size(self):
        return (self.width, self.height)

    @size.setter
    def size(self, val):
        self.width, self.height = int(val[0]), int(val[1])

    def copy(self):
        return Rect(self.x, self.y, self.width, self.height)

    def move(self, dx, dy):
        return Rect(self.x + int(dx), self.y + int(dy), self.width, self.height)

    def move_ip(self, dx, dy):
        self.x += int(dx); self.y += int(dy)

    def inflate(self, dx, dy):
        dx, dy = int(dx), int(dy)
        return Rect(self.x - dx // 2, self.y - dy // 2, self.width + dx, self.height + dy)

    def inflate_ip(self, dx, dy):
        dx, dy = int(dx), int(dy)
        self.x -= dx // 2; self.y -= dy // 2; self.width += dx; self.height += dy

    def clip(self, other):
        o = other if isinstance(other, Rect) else Rect(other)
        x1, y1 = max(self.x, o.x), max(self.y, o.y)
        x2, y2 = min(self.right, o.right), min(self.bottom, o.bottom)
        return Rect(x1, y1, max(0, x2 - x1), max(0, y2 - y1))

    def collidepoint(self, *args):
        if len(args) == 1:
            px, py = args[0]
        else:
            px, py = args[0], args[1]
        return self.x <= px < self.x + self.width and self.y <= py < self.y + self.height

    def colliderect(self, other):
        o = other if isinstance(other, Rect) else Rect(other)
        return (
            self.x < o.x + o.width
            and self.x + self.width > o.x
            and self.y < o.y + o.height
            and self.y + self.height > o.y
        )

    def union(self, other):
        o = other if isinstance(other, Rect) else Rect(other)
        x1, y1 = min(self.x, o.x), min(self.y, o.y)
        x2, y2 = max(self.right, o.right), max(self.bottom, o.bottom)
        return Rect(x1, y1, x2 - x1, y2 - y1)

    def contains(self, other):
        o = other if isinstance(other, Rect) else Rect(other)
        return (
            self.x <= o.x
            and self.y <= o.y
            and self.right >= o.right
            and self.bottom >= o.bottom
        )

    def normalize(self):
        if self.width < 0:
            self.x += self.width
            self.width = -self.width
        if self.height < 0:
            self.y += self.height
            self.height = -self.height

    def clamp(self, other):
        o = other if isinstance(other, Rect) else Rect(other)
        x, y = self.x, self.y
        if self.width >= o.width:
            x = o.x + o.width // 2 - self.width // 2
        elif x < o.x:
            x = o.x
        elif x + self.width > o.right:
            x = o.right - self.width
        if self.height >= o.height:
            y = o.y + o.height // 2 - self.height // 2
        elif y < o.y:
            y = o.y
        elif y + self.height > o.bottom:
            y = o.bottom - self.height
        return Rect(x, y, self.width, self.height)

    def __eq__(self, other):
        if isinstance(other, Rect):
            return (self.x, self.y, self.width, self.height) == (other.x, other.y, other.width, other.height)
        if isinstance(other, (tuple, list)) and len(other) == 4:
            return (self.x, self.y, self.width, self.height) == tuple(other)
        return NotImplemented

    def __len__(self):
        return 4

    def __getitem__(self, idx):
        return (self.x, self.y, self.width, self.height)[idx]

    def __iter__(self):
        yield self.x
        yield self.y
        yield self.width
        yield self.height

    def __repr__(self):
        return f"<rect({self.x}, {self.y}, {self.width}, {self.height})>"
