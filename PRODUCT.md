# Dispatch

<!-- impeccable:product-schema 1 -->

## Platform

web

## Stack

Delegated. Python 3.9+ standard library, Git, plain HTML, CSS and JavaScript. No build service.

## Users

Engineers following local Codex sessions and reviewing changes by two agents in the same project. They need to spot an unanswered request, compare working versions and check exactly what passed.

## Product Purpose

Connect a trusted Git checkout, create a sibling worktree and compare live previews on one page. Show the next action when a check or launch fails. Open local Codex sessions on launch when available. From a session, see progress, inspect the full check and open the agent’s registered preview. For managed tasks, give each task a Git worktree and an independently stoppable HTTP preview. Link the latest full check to that specific checkout and its contents.

## Operating Context

A developer runs the command locally on a trusted workstation. Codex activity is inferred from local events. A trusted checkout can run an automatic check on a completed Codex turn. A separate CLI report describes a handoff. Its source is self-declared. The isolated demo supplies synthetic handoffs and runs real checks and processes.

## Product Principles

- Make the question and its preview easy to find.
- Use evidence from the current files. Withhold a success claim when identity is uncertain.
- Keep process ownership local to a single supervisor.
- Make the first run work without accounts, network access or machine-specific defaults.

## Accessibility & Inclusion

Provide keyboard operation, narrow layouts, explicit text for every state and support for reduced motion.
