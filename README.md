# AAP + Terraform front door demo

A portable v0.1 workshop repository: one bootstrap machine configures existing AAP and Terraform Enterprise/HCP Terraform, then leaves the runtime to those platforms.

**Scope:** real AAP/TFE orchestration with selectable real AWS EC2 or mock infrastructure. Enterprise integrations remain explicitly mocked. Live AWS mode is implemented but has not been exercised against live platforms.

## Run from credentials

Copy `.env.example` to `.env`, fill in platform addresses/tokens and AWS credentials (or a local AWS profile), then run:

```bash
./scripts/demo.sh run --check
./scripts/demo.sh run
```

For AAP, provide `CONTROLLER_USERNAME` and `CONTROLLER_PASSWORD`, or `CONTROLLER_OAUTH_TOKEN`. Password login creates a write token for the invocation and revokes it on exit; `--check` only checks login without creating a token. Password API authentication must be enabled. A forced process kill can leave a token to revoke manually. Use the HTTPS origin in `AAP_HOST`; `/api/controller/` is the default gateway API prefix, or set `AAP_API_PREFIX=/api/` for an older direct controller.

The launcher loads `.env` automatically as literal data; exported environment values take precedence. It creates isolated AWS networking unless you explicitly supply a subnet, and discovers an Amazon Linux 2023 image, configures the dedicated platforms, and launches AAP. Review the real Terraform plan and approve in AAP. Use `--fault cmdb_timeout` for compensation and `--teardown` to remove the owned demo after success. Each run requires an empty workspace.

**One-time packaging requirement:** the maintainer publishes the code and builds/registers `AAP_EXECUTION_ENVIRONMENT`. The launcher automatically uses the checkout's Git `origin` and exact `HEAD`; users do not enter SCM details in `.env`. Automatically inferred GitHub SSH origins are converted to HTTPS for AAP, because the presenter’s laptop SSH key is not available there. Explicit source URLs and origins paired with `AAP_SCM_CREDENTIAL` keep their chosen transport. Private repositories still need an appropriate AAP source-control credential. Commit and push changes before distribution: an automatically selected revision refuses a dirty checkout, and AAP's project sync verifies that the commit is reachable before launching a workflow. Existing AAP and TFE/HCP Terraform services are required; this command does not install them or obtain licences.

For a downloadable release without `.git`, the maintainer supplies `config/package.json` containing `scm_url` and the full published `scm_revision`. See `config/package.example.json`. Developers may optionally override these using `DEMO_SCM_URL` and `DEMO_SCM_REVISION`; neither is required from a demo user. Explicit release revisions select published code, not uncommitted local edits.

AWS mode copies the resolved AWS credentials into **sensitive variables in the dedicated TFE workspace**; never into generated local configuration or logs. Temporary credentials must remain valid through approval and cleanup; rerunning the launcher refreshes them. This lab convenience does not implement OIDC. `--check` performs reads only against the services, but creates a local ownership/configuration record. It cannot prove provisioning permissions. Retain `.runs/launcher` for repeat runs and teardown.

See [live EC2 setup and boundaries](docs/live-ec2.md). The older network path below remains no-cloud.

## EC2 workflow

The repository now includes an executable EC2 success and failure-cleanup
scenario, alongside the original remote network demo:

```bash
./scripts/demo.sh ec2 all
```

This runs **real local Ansible and Terraform**, with **clearly labelled mocks for
TFE orchestration, AWS EC2 and enterprise integrations**. It needs no platform
credentials. It verifies success, CMDB timeout after a write, scoped cleanup,
unchanged replay and incomplete-cleanup recovery. This local path has not run on real AAP/TFE. The bootstrap now also supports
`scenario: ec2` for a real AAP approval and remote TFE lifecycle, with selectable AWS or mock EC2 and mocked enterprise integrations. Use `config/ec2.yml.example` and the
[live EC2 setup and access checklist](docs/live-ec2.md).
See [the EC2 runbook and evidence boundaries](docs/ec2-demo.md).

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

VS Code workspace settings associate `config/profiles/*.yml` with the local demo profile schema instead of SchemaStore's unrelated cfgd Profile schema. Profiles use `demo_defaults`; the merged settings are validated by `demo_contract` during bootstrap.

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

Pytest loads the bundled modules through `tests/conftest.py`; VS Code and `mypy.ini` use the same `library` and `scripts` import roots. Workspace settings enable workspace-wide strict Pylance analysis and run mypy with the project's `.venv`. All first-party functions are annotated, and mypy checks their bodies. Development dependencies include PyYAML stubs. Ansible's unstubbed dynamic module interfaces are typed at the dependency boundary; narrow import/signature exemptions cover only Ansible and the pinned HCL parser, not first-party logic. `pyproject.toml` keeps Black and Ruff consistent with the existing 79-column, Python 3.11-compatible style. Generated virtual environments, downloaded collections and run artifacts are excluded from linting. With the tools installed, run:

```sh
black --check .
ruff check .
flake8
mypy --python-executable .venv/bin/python
.venv/bin/python -m pytest -q tests
```

SonarQube for IDE checks the first-party Python files. Orchestration, ownership inspection and scenario validation use focused helpers to stay within its cognitive-complexity limit without disabling rules. Environment assignments are parsed as literal data without a backtracking assignment regex. Keep private `.env` files and downloaded/generated content out of scans.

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

## Publishing the execution image once

Push `.github/workflows/publish-ee.yml`, then run **Actions → Publish execution environment → Run workflow** on the published revision. It builds the exact dependencies in `execution-environment.yml` for Linux amd64 and publishes `ghcr.io/<owner>/<repository>-ee:<commit>`. Copy the immutable `AAP_EXECUTION_ENVIRONMENT_IMAGE` reference from the workflow summary into the lab `.env`. The launcher registers a missing EE automatically before creating TFE resources. The Linux amd64 image has been built locally and its runtime imports, Terraform collection and offline contract playbook checked as the runtime user. GitHub publication and AAP image-pull execution have not yet been validated.

For credential-only use by other presenters, make the package public once in GitHub package settings. Otherwise create an AAP Container Registry credential for GHCR and set `AAP_REGISTRY_CREDENTIAL` to its name. This is a package maintainer step. The AAP execution node needs network access to pull the image and must use amd64. A registered EE name alone does not prove the image contains the required dependencies or can be pulled; validate the first job before presenting. The shared EE registration is retained on demo teardown.
