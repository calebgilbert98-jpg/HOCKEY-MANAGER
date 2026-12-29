#!/usr/bin/env python3
# Copyright (c) 2026 Puck Dynasty contributors. All rights reserved.
"""Compatibility shim: EmailGenerator lives in game_classes.

Deadline-deal / deadline-passed emails imported it from this
(nonexistent) module inside a bare except/pass, so those inbox
messages silently never arrived. Re-export the canonical class so
every caller works; new code should import from game_classes.
"""
from game_classes import EmailGenerator, EmailMessage

__all__ = ["EmailGenerator", "EmailMessage"]
