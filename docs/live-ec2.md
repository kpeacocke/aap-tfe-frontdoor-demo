# Real AAP/TFE EC2 workflow

The bootstrap now supports `scenario: ec2`, registering an EC2-specific AAP
workflow and dedicated TFE project/workspace. The `.env` launcher selects real AWS by default; the older example YAML selects mock EC2. Downstream integrations remain labelled mocks. This path uses actual HashiCorp collection modules for
configuration uploads, plans, applies, output retrieval and destroy runs.

**Validation status:** offline configuration/schema/guard tests and mock artifact
handoff passed. No real AAP/TFE bootstrap, approval, apply or compensation run
has been executed. Do not present this code as validated against a customer
platform until the live acceptance sequence below passes.

## Credentials-driven launcher

Use `.env.example` and `./scripts/demo.sh run`. This creates platform objects and queues a workflow; it pauses for the presenter's approval in AAP. `run --fault cmdb_timeout` injects a mock integration failure after the real EC2 apply and attempts real Terraform destruction. `run --teardown` refreshes lab credentials through bootstrap and removes the owned deployment. The original failed workflow remains failed even when compensation succeeds; inspect its evidence to distinguish successful cleanup from recovery pending.

The launcher selects a standard enabled Availability Zone offering the requested instance type, and pins the managed subnet to it. Existing subnets are checked against the same offering list. This verifies support, not real-time capacity.

Required AWS permissions include STS identity, EC2 DescribeInstanceTypeOfferings, DescribeAvailabilityZones, other EC2 describe, instance launch/tag/terminate and related EBS operations. Default image discovery also needs SSM GetParameter. Without an explicit subnet, Terraform creates an isolated VPC, subnet and security group alongside the instance. The supplied AWS identity also needs VPC/subnet/security-group create, tag, describe and delete permissions. No default VPC is required. Explicitly supplied networking is reused and never deleted. Existing network resources are not changed or deleted. The managed demo network has no internet gateway, NAT gateway, public IP, ingress or egress rules. The supplied credentials are stored as sensitive TFE workspace variables; temporary sessions must remain valid through cleanup. No AWS credentials are injected into AAP jobs. No SSH, guest configuration, or Windows functionality is claimed.

The package maintainer must publish this exact revision and build/register the execution environment once. All platform endpoints require trusted HTTPS. AAP bootstrap needs lab administrator rights; TFE needs project/workspace creation and remote-run rights. A single TFE user token can bootstrap and run in a disposable lab; a separate runtime identity can be supplied.

## Required access for the first live platform demo

Mock mode requires no AWS credentials. Live mode requires AWS credentials; neither mode needs AD, DNS, CMDB, patching or email credentials.

| Item | Exact input or permission |
| --- | --- |
| AAP platform | Reachable HTTPS origin, version, `/api/controller/` gateway prefix or `/api/` direct-controller prefix, trusted CA and outbound access from execution nodes to TFE |
| AAP bootstrap identity | `CONTROLLER_OAUTH_TOKEN`: dedicated lab administrator able to read/create/update organisations, global credential types, credentials, SCM projects, inventory/hosts, job templates, workflows and approval nodes; deletion rights are needed for teardown |
| AAP presenter | Login with execute access to the dedicated workflow and approval eligibility; this does not establish strict requester separation |
| Execution environment | Existing registered EE name built from this repository, pinned image digest, registry pull credential if private; image must contain the pinned Python dependencies and collections |
| Git | Repository URL containing these changes and full 40-character commit SHA reachable by AAP; existing Source Control credential name if private |
| TFE/HCP Terraform | HTTPS origin, version/service, existing organisation, supported selected Terraform version, capacity to execute remote runs and create a dedicated project/workspace |
| TFE bootstrap identity | `TFE_TOKEN`: user/team token with read and create/update project/workspace/variable permissions; teardown also needs delete rights and destroy-run rights. Organisation tokens cannot create runs |
| TFE runtime identity | `TFE_RUNTIME_TOKEN`: separate user/team token permitted on the new dedicated workspace to upload configurations, create/inspect runs, plan/apply/destroy, cancel/discard and read state outputs |
| Runtime access assignment | Grant the runtime identity inherited project access or workspace access after bootstrap and before launch. Bootstrap does not assign TFE team permissions |
| Network and trust | Bootstrap machine to AAP/TFE APIs and package sources; AAP SCM sync to Git; execution environment pulls from registry; execution nodes to TFE API and its configuration-upload host; trusted CA chain in each relevant runtime |
| Demo ownership | Stable UUID, unique prefix, and explicit `allow_destroy_on_failure: true` for this empty dedicated demonstration workspace |

Inject the three tokens from a secret manager or environment. Do not commit them
or put them into chat/configuration files. Existing TLS validation remains enabled.
TFE run tasks, policies or external approval gates may delay or block runs; test
them and do not bypass them to make the demonstration pass.

## Bootstrap and launch

1. Publish the updated repository and build/register its execution environment.
   The remote EC2 workflow needs no local Terraform executable in the EE: TFE
   runs Terraform. The earlier local mock runner does require a local CLI.
2. Copy `config/ec2.yml.example` to `config/ec2.yml`. Fill in real origins, Git
   revision, EE name, TFE organisation, supported Terraform version and owner UUID.
3. Inject the tokens, then run from the repository:

   ```bash
   PYTHON=python3.13 ./scripts/demo.sh bootstrap local-demo "$PWD/config/ec2.yml"
   ```

   `local-demo` supplies defaults; with the EC2 config this creates **real**
   platform objects. It does not launch the workflow automatically.
4. Grant runtime TFE access and presenter AAP access. Open
   `<prefix>-ec2-service` in AAP. The survey has a request ID and fault selector:
   `none`, `cmdb_timeout` or `cleanup_failure`.
5. Review the exact `ec2_run_id` and `ec2_configuration_version` from the plan job,
   inspect that run in TFE, and approve in AAP.

Sequence:

`ec2_precheck → ec2_plan → approval → ec2_apply → ec2_onboard → ec2_evidence`

Plan, approval, apply and onboarding failures go to `ec2_cleanup`. Approval
rejection/timeout never routes to apply. Cleanup finishes with a failed task even
when compensation succeeds, preserving the failed provisioning outcome.

## Evidence and compensation

- **Real:** AAP workflow/approval, TFE configuration upload and remote execution,
  exact approved run, output checks, failure routing and TFE destroy.
- **Mock mode:** Terraform `terraform_data` represents an EC2 instance; AD/DNS/CMDB
  objects, patch result and email outbox are synthetic AAP workflow artifacts.
  These are not external API calls, persistent enterprise records or a quota service.
- **Success:** `ec2_evidence.outcome=succeeded`, exact run/configuration IDs, mock
  or real EC2 output and mock success notification. The dedicated workspace retains one resource with existing networking, or four with the managed network, for inspection.
- **CMDB timeout:** onboarding publishes the mock CMDB object before failing.
  Cleanup verifies originating run/workspace/configuration, checks current output
  against this request, compensates mock records and starts an explicit TFE
  destroy plan. It applies only that destroy run and verifies zero resources.
- **Cleanup failure:** `cleanup_failure` deliberately stops compensation before
  destruction; artifact evidence remains `recovery_pending` with residual IDs.
- **Unknown ownership, partial apply, intervening run, API/policy failure:** refuse
  automatic destruction and keep recovery pending. Inspect original and destroy
  run IDs. This is bounded fail-closed demo recovery, not a production retry engine.

The dedicated workspace must be empty before each provisioning scenario. After
success or an intentionally incomplete cleanup, use the owned teardown before
re-bootstrap/relaunch (or a fresh prefix/owner configuration). Do not manually
clear state to satisfy the check. An operator can inspect the exact resources,
then authorise teardown with `DEMO_DESTROY_OWNER` matching the configured UUID:

```bash
PYTHON=python3.13 ./scripts/demo.sh teardown local-demo "$PWD/config/ec2.yml"
```

The AAP organisation shell remains as in the original demo. The selected
scenario determines all managed names and guards; existing network deployments
are separate `<prefix>-network-service` resources and are not silently migrated.
Only this workflow and its runtime identity should write the dedicated workspace.
Run checks detect intervening work, but do not provide a distributed transaction
across AAP, TFE and enterprise systems.

## Live acceptance checklist

Run and record AAP job IDs and TFE run URLs for success, CMDB failure/cleaned,
cleanup failure/recovery pending, approval denial and timeout. Verify the mock
state artifact from the failed onboarding job reaches cleanup on your AAP version.
Verify credential injection, upload-host connectivity, output types, actual TFE
terminal statuses, repeat bootstrap and owned teardown. Test foreign/intervening
run refusal. Local tests cannot establish those platform behaviors.

## Later access to replace the mocks

The real AWS adapter now exists in `terraform/ec2-aws`, with account/region/request guards and an owned EC2 instance and, by default, three owned network resources. It defaults to Amazon Linux 2023 with no public IP, using its own isolated network by default or explicitly selected existing networking; it does not demonstrate Windows domain join. Enterprise adapters still need implementation and contract tests. Live platform acceptance remains outstanding.

- **AWS:** isolated sandbox account, region, scoped role for Terraform plan/apply/
  destroy and describe/tag operations on the agreed EC2 resources; approved AMI,
  subnet, security groups, instance profile and instance type; budget and cleanup
  agreement. Prefer short-lived workload identity rather than long-lived keys.
- **AD:** lab domain, approved domain-join/computer-object operation, target OU,
  delegated account, Windows connection method, CA/DNS reachability.
- **Infoblox:** test WAPI URL/version, network view/DNS zone, scoped record
  create/read/delete credentials and cleanup semantics.
- **ServiceNow:** test instance, agreed CMDB class and reconciliation key, API
  identity with the necessary create/read/update/retire/delete operations.
- **Patching:** Windows/SSM or approved management access, patch baseline, reboot
  policy and health checks.
- **Email:** sandbox SMTP/API endpoint, scoped sending credential and test recipient.

References: existing `docs/architecture.md`, HashiCorp permissions model
https://developer.hashicorp.com/terraform/cloud-docs/users-teams-organizations/permissions
and installed collection argument schemas checked by `scripts/validate.sh`.
