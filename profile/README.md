<p align="center">
  <img src="https://raw.githubusercontent.com/closure-labs/.github/main/profile/assets/closure-labs.png" alt="Closure Labs logo" width="144" />
</p>

<h1 align="center">Closure Labs</h1>

<p align="center">
  <strong>Less guesswork. More reproducibility.</strong><br />
  Open-source desktops, infrastructure, and build tooling—defined in code.
</p>

<p align="center">
  <a href="https://github.com/closure-labs/finite">Explore Finite</a> &nbsp;·&nbsp;
  <a href="https://github.com/closure-labs/maestro">Explore Maestro</a> &nbsp;·&nbsp;
  <a href="https://github.com/closure-labs/once">Explore Once</a>
</p>

---

## Your setup should be more than a history of commands.

We build practical declarative systems for people who want to understand, customize, and reproduce their setup—not reconstruct it from memory.

Start with your desktop, your virtualization stack, or your Nix build workflow. Different projects. One direction: make the configuration explicit, the process reviewable, and the result yours.

## Finite

### Your desktop, declared.

A **Bluefin-based GNOME desktop** with **Nix and Home Manager** for your applications and personal settings. An image-based system underneath. A configuration you control on top.

Choose Bluefin or Bluefin DX and shape your environment with role-based presets. Add your own packages and settings in `customize.nix`; Finite preserves that file when it refreshes its managed configuration.

**What stands out:** Signed system images, system rollback, role-based setup, and persistent personal customization.

**Start here for:** A daily Linux workstation with a declarative user environment.

[Explore Finite →](https://github.com/closure-labs/finite) · [Installation guide](https://github.com/closure-labs/finite/blob/main/docs/installation.md) · [Make it yours](https://github.com/closure-labs/finite/blob/main/docs/configuration.md)

## Maestro

### Your virtualization appliance, defined in code.

**Xen Orchestra Community Edition, packaged as a NixOS VM appliance for XCP-ng.** Bring declarative configuration to the appliance that manages your virtual infrastructure.

Build a sealed XCP-ng template and give each clone its own machine identity. Operate it through a guided console or `maestroctl`, with configuration previews, atomic upgrades, and NixOS boot generations for rollback.

**What stands out:** Reviewable appliance configuration, verified installation artifacts, software bills of materials, and build attestations.

**Start here for:** Running Xen Orchestra on a reproducible, customizable NixOS foundation.

[Explore Maestro →](https://github.com/closure-labs/maestro) · [Deployment guide](https://github.com/closure-labs/maestro/blob/main/docs/installation.md) · [Architecture](https://github.com/closure-labs/maestro/blob/main/docs/architecture.md)

## Once

### Before you build again, check what already happened.

An **experimental Rust CLI for policy-aware Nix build reuse**. Once checks whether the same fully resolved Nix derivation already has an accepted build trace, so a workflow can skip redundant work when its trust policy allows it.

Use `once check` to inspect, or `once run` to build on a miss and evaluate the resulting trace. Integrate with GitHub Actions, consume structured JSON results, and keep protected CI policy in a separate, commit-pinned flake.

**Start here for:** Exploring build reuse with explicit trust decisions, rather than treating every cache hit as sufficient evidence.

> **Proof of concept:** Targets x86_64 Linux with upstream Nix 2.35+. Reuse currently relies on a trusted local store; remote build-trace acceptance remains unsupported. Acceptance is a policy decision about a signed claim—not independent proof of computation.

[Explore Once →](https://github.com/closure-labs/once) · [Try the demo](https://github.com/closure-labs/once/blob/main/docs/poc-demo.md) · [Understand the trust model](https://github.com/closure-labs/once/blob/main/docs/threat-model.md)

## More from the lab

| Project | What it adds |
| --- | --- |
| [xo-nixpkg](https://github.com/closure-labs/xo-nixpkg) | Nix packages for Xen Orchestra Community Edition and libvhdi, with stable, latest, and rolling package outputs. |
| [once-policy](https://github.com/closure-labs/once-policy) | An external trust-policy flake for Once, pinned by full Git commit for protected CI workflows. |

<details>
<summary><strong>Workstation experiments and build sandboxes</strong></summary>

**[determinate-wsl](https://github.com/closure-labs/determinate-wsl)** — A NixOS-on-WSL configuration with Determinate Nix. Currently a single-host reference using a local Den checkout; expect adaptation rather than a drop-in installation.

**[finbox](https://github.com/closure-labs/finbox)** — A sandbox for Finite's BlueBuild image work. For the main desktop project, start with [Finite](https://github.com/closure-labs/finite).

</details>

## The idea behind the lab

**Make state explicit.** Put intended behavior in reviewable configuration, not tribal knowledge.

**Make changes recoverable.** Favor pinned inputs, atomic updates, and rollback paths where the platform supports them.

**Make trust visible.** Treat signatures, provenance, and policy as things to inspect—not reasons to stop asking questions.

## Build with us

Try a project, improve a guide, share a reproducible bug report, or send a focused pull request. Hardware testing, Nix packaging, and security review are valuable contributions alongside code.

Bring feedback to the relevant repository: [Finite](https://github.com/closure-labs/finite/issues), [Maestro](https://github.com/closure-labs/maestro/issues), or [Once](https://github.com/closure-labs/once/issues). For sensitive security reports, follow the project's reporting guidance instead of opening a public issue.

**Found something useful? Star its repository and share what you build.**

---

<p align="center"><strong>Less setup folklore. More closure.</strong></p>
