---
bump: patch
---
- Install-time check: macOS runs every install route in one job instead of four, so a weekly run
  no longer fails when GitHub has too few macOS runners (on Nov 16 and 23 the macOS jobs waited
  15 minutes for a runner and were cancelled before they started). Linux keeps one job per route.
