---
id: {{id}}
title: {{title}}
status: open
priority: {{priority}}
parent_prd: {{parent_prd}}
allowed_files:{{allowed_files_yaml}}
disallowed_files:{{disallowed_files_yaml}}
required_checks:{{required_checks_yaml}}
required_reviews:{{required_reviews_yaml}}
---

# {{title}}

## Context

Parent PRD: `{{parent_prd_path}}`

## Acceptance

{{acceptance}}

The PR stays under 300 changed lines, tests counted. When a review names a fault, look for the same fault
everywhere and answer each place.
