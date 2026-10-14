# AAP + Terraform front door demo

A portable v0.1 workshop repository: one bootstrap machine configures existing AAP and Terraform Enterprise/HCP Terraform, then leaves the runtime to those platforms.

**Scope:** real platform configuration, Terraform configuration uploads, remote plans/applies, an AAP approval gate and durable job evidence. The sole provider path is **no-cloud**, using Terraform's built-in `terraform_data`. Network configuration is explicitly simulated and stored in AAP artifacts. No AWS resources or network devices are changed. This is a governed workflow demonstration, not production network automation.

## Quick start

Requirements: Bash, Git, Python 3.11–3.13 with venv support, package/collection download access, an existing AAP/controller instance, an existing TFE/HCP Terraform organisation with projects and remote execution, and a registry for the execution environment. `local-demo` still needs AAP and TFE for platform orchestration; offline validation does not.

1. Publish this repository to a Git server reachable by AAP. Record the full commit SHA. A local working folder alone cannot be used by an AAP SCM project.
2. Build and publish an execution environment using `execution-environment.yml` and Ansible Builder 3. Register it in AAP as `frontdoor-demo-ee` (or your chosen name). The bootstrap host's venv is **not** the AAP execution environment. This repository does not install AAP, TFE or the portal.
3. Copy and edit the configuration:

   ```bash
   cp config/demo.yml.example config/demo.yml
   python3 -c 'import uuid; print(uuid.uuid4())'
   ```

   Set the generated `owner_id`, a unique prefix, platform origins, existing TFE organisation, SCM URL/commit and existing EE name. Keep the owner ID stable across reruns and teardown. File values override profile defaults recursively; remove an example value if you want its profile default.
4. Supply credentials through your secret manager or interactive shell. Required environment variable names:

   | Variable | Purpose |
   | --- | --- |
   | `CONTROLLER_OAUTH_TOKEN` | Bootstrap token able to create the dedicated organisation, custom credential type and demo objects |
   | `TFE_TOKEN` | Bootstrap **user/team** token able to manage projects, workspaces, variables and destroy runs |
   | `TFE_RUNTIME_TOKEN` | Separate user/team token allowed to upload configurations, plan/apply, cancel/discard and read outputs for the demo workspace |

   An organisation token cannot create Terraform runs. Provision the runtime team's project/workspace access through your existing access process. Do not grant workshop users direct access to this token. No AWS credential is needed.
5. Run the bootstrap:

   ```bash
   PYTHON=python3.13 ./scripts/demo.sh bootstrap local-demo
   # Alternatives:
   PYTHON=python3.13 ./scripts/demo.sh bootstrap rhpds /absolute/path/demo.yml
   PYTHON=python3.13 ./scripts/demo.sh bootstrap customer-sandbox /absolute/path/demo.yml
   ```

The wrapper creates `.venv`, installs pinned Python dependencies and collections, then runs `bootstrap/bootstrap.yml`. It never launches the demo automatically. Profiles are connection/default presets, not lab provisioning integrations.

For an EE build, on a machine with Ansible Builder 3 and Podman:

```bash
ansible-builder build -f execution-environment.yml -t registry.example.com/workshops/frontdoor-demo-ee:0.1
podman push registry.example.com/workshops/frontdoor-demo-ee:0.1
```

Register the resulting image digest and any required registry credential in AAP. For private Git, reference an existing Source Control credential using `demo.aap.scm_credential`.

## Launch

Open `<prefix>-network-service` under AAP workflows. Supply a change reference. Review the plan job's exact `demo_run_id` in TFE, then approve the AAP gate. The workflow is serial and intended to be the only writer to its dedicated workspace. Service name, environment, VLAN and subnet are configured by bootstrap, not arbitrary launch extra variables.

The evidence job exposes `demo_evidence` through AAP job artifacts. No file on the bootstrap machine is needed. See [the workshop script](docs/demo-script.md).

## Repeat runs and credentials

Bootstrap reconciles named objects and descriptions rather than creating new copies; it does not upload Terraform configuration versions or create runs. Runtime launches intentionally create a new configuration version and run. An unchanged request produces a no-change Terraform plan and still passes through approval and validation.

Runtime credential secrets use `update_secrets: false` for repeatability because encrypted secrets cannot be compared. To rotate the credential, export the new `TFE_RUNTIME_TOKEN` and `ROTATE_RUNTIME_TOKEN=true`, rerun bootstrap, then unset the rotation flag. Never put tokens into config files or command-line extra vars.

`ansible.controller` and `ansible.platform` are not redistributed here: certified Automation Hub access was not supplied. v0.1 uses the public `awx.awx` controller collection with an explicit API prefix, plus `hashicorp.terraform`. This is not a Red Hat support certification. See [schema decisions and sources](docs/architecture.md).

## Teardown

First finish/cancel running AAP workflows and resolve any pending TFE runs. Export the bootstrap credentials and set `DEMO_DESTROY_OWNER` to the exact UUID in your configuration using your shell or secret manager, then:

```bash
PYTHON=python3.13 ./scripts/demo.sh teardown local-demo
```

Ownership checks run before any write. Teardown destroys the owned Terraform state resources, safe-deletes the empty workspace, deletes its dedicated TFE project, then removes the known AAP workflow, templates, inventory, SCM project and runtime credential/type. It refuses foreign names/markers, unexpected inventory children, other project workspaces and active jobs. It never force-deletes Terraform state or force-unlocks a workspace.

The **empty AAP organisation shell is deliberately retained** to preserve memberships and audit scope; remove it manually if appropriate. Existing EEs, external SCM credentials, TFE organisations, portal installations and Git repositories remain. A second teardown should find no managed child resources and perform no destructive work. If a previous Terraform destroy is still running after a timeout, resolve that run before retrying.

## Validation

```bash
PYTHON=python3.13 ./scripts/demo.sh validate
# After dependencies are installed:
./scripts/validate.sh
.venv/bin/python tests/local_lifecycle.py
```

Validation checks YAML/HCL, shell syntax, actual installed collection argument schemas, all playbook syntax, ownership guards and invalid requests. With Terraform installed it also runs native format/init/validate. The local lifecycle test uses real local Terraform, separate Ansible processes for network/validation/evidence, and a no-change second plan before destroy. It does not emulate successful remote AAP/TFE deployment.

See [validation evidence](docs/validation.md) for what was actually run and the live acceptance checklist. Live bootstrap idempotency, gateway compatibility, remote approval and teardown remain acceptance tests for your target instances.

## Layout

- `bootstrap/`: configuration, ownership preflight and teardown
- `config/`: example, three profiles and an explicitly non-installable portal contract
- `ansible/playbooks/`: seven runtime stages and shared request validation
- `terraform/no-cloud/`: the sole v0.1 provider path
- `library/`: small read-only ownership and contract validation modules
- `execution-environment.yml`, `requirements*.txt`, `collections/`: runtime dependencies
- `tests/`, `scripts/`, `docs/`: repeatable validation and workshop operations

TLS verification defaults to enabled. Use trusted private CAs in the bootstrap machine and EE trust stores. AAP origins must omit the API suffix; configure `/api/controller/` for a gateway and `/api/` for direct controller/AWX. TLS bypass is an explicit configuration choice only for isolated disposable labs.
