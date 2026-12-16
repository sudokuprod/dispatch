# Dispatch

<!-- impeccable:product-schema 1 -->

## Platform

web

## Stack

Delegated. Python 3.9+ standard library, Git, plain HTML, CSS and JavaScript. No build service.

## Users

Engineers reviewing changes by two agents in the same project. They need a decision queue, two working versions and a way to check exactly what passed.

## Product Purpose

Give each task a Git worktree and an independently stoppable local HTTP preview. Link the latest full check to that specific checkout and its contents.

## Operating Context

A developer runs the command locally on a trusted workstation. A CLI report describes a handoff. Its source is self-declared. The demo supplies synthetic handoffs and runs real checks and processes.

## Product Principles

- Make the question and its preview easy to find.
- Use evidence from the current files. Withhold a success claim when identity is uncertain.
- Keep process ownership local to a single supervisor.
- Make the first run work without accounts, network access or machine-specific defaults.

## Accessibility & Inclusion

Provide keyboard operation, narrow layouts, explicit text for every state and support for reduced motion.
