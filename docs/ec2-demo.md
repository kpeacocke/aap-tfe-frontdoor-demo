# EC2 replacement demo

This scenario extends the existing AAP + TFE repository in place. The original
network demo and real AAP/TFE bootstrap remain available and unchanged in scope.
The new entry point runs the EC2 sequence with explicit mocks.

## Run it

From this repository, with Ansible and Terraform installed:

```bash
./scripts/demo.sh ec2 all
# Or select one:
./scripts/demo.sh ec2 success
./scripts/demo.sh ec2 failure
./scripts/demo.sh ec2 cleanup-failure
```

No cloud account, credentials, package downloads or remote platform are needed.
The runner prefers `.venv/bin/ansible-playbook`, then Ansible on PATH. Override
with `ANSIBLE_PLAYBOOK=/absolute/path/ansible-playbook` if needed. Python uses
only the standard library. Ansible tasks use built-ins and `library/ec2_mock.py`.
The existing `demo.sh deps` path can install the repository dependencies when needed.

Each invocation makes an isolated `.runs/ec2-<time>-<id>/` directory and prints
its report path. Preserve this directory for evidence. The scenario runner exits
zero only if all requested scenarios satisfy their independent assertions.
A failure-cleanup *playbook* still exits nonzero, correctly recording that the
provisioning request failed; the scenario runner verifies that expected failure.

## What is real and what is mocked

| Component | This runnable scenario |
| --- | --- |
| Ansible task sequence, block/rescue, failure status and set_stats | Real local execution |
| Terraform init, saved plan, apply, outputs, state and destroy | Real local CLI, built-in terraform_data only |
| TFE orchestration, workspace/configuration/run IDs | **MOCK adapter**, not a TFE server or HTTP API emulator |
| AAP controller, workflow UI, portal and human approval | **Not exercised**; approved input is a labelled test fixture |
| AWS EC2, AD, Infoblox, ServiceNow, patching and email | **MOCK** objects/outbox in a local ledger |
| Deployment records and project/user allocation | Authored local demo logic, not native AAP features |

Mock identifiers start with `MOCK-`. `192.0.2.10` is illustrative, not an EC2
address. No AWS provider is installed and no infrastructure or email is created
outside the local evidence directory. The mock adapter keeps TFE's role visible:
create a plan, capture workspace/configuration/run identity, apply that exact
saved plan, consume outputs, then destroy owned state through Terraform.
It does **not** prove TFE API compatibility, remote queue behavior, authentication,
policy checks, durable HA storage or distributed AAP job handoff.

## Scenarios and acceptance evidence

1. **Success:** validated request and mock approval, atomic allocation reservation,
   MOCK TFE plan and exact-run apply, AD, DNS, CMDB, patch/health and success email.
   The runner checks stage order, all four integration records, allocated quota,
   one Terraform object, one success notification, unchanged second Terraform
   plan and an identical-request replay with no duplicate effects.
2. **Failure cleanup:** CMDB creates its object, then reports a simulated timeout.
   The playbook reads the ledger by request ID to resolve the ambiguous write,
   removes only owned integration objects, destroys the owned Terraform state,
   verifies absence, releases capacity and records a failure notification.
   No patching or success email occurs. The request ends `failed_cleaned` while
   the Ansible job remains failed.
3. **Cleanup failure:** the same timeout occurs, then DNS deletion fails. The
   request stays `recovery_pending`, with AD, DNS and Terraform residuals and a
   retained reservation. It does not destroy infrastructure, release quota or
   claim completion. This is deliberate operator recovery evidence.

Every scenario seeds an unrelated `FOREIGN-DNS` object. Verification requires
it to remain byte-for-byte unchanged. Input contracts reject path traversal,
unknown identities, denied approval fixtures and request-ID reuse with different
parameters. Unit tests cover quota concurrency and wrong-run/foreign-object guards.
The local request identities are fixture validation, **not real authentication**.

## Presenter route

Open `report.json` first and explain the mock boundary. Then show:

- `success/ansible.log`: the customer journey in execution order.
- `success/ledger.json`: request, exact run identity, mock resource IDs and outbox.
- `success/REQ-SUCCESS/terraform.log`: real saved-plan apply and no-change behavior.
- `failure/ansible.log`: injected CMDB failure, rescue path and failed job outcome.
- `failure/ledger.json`: CMDB write, reconciliation, scoped deletions and released quota.
- `cleanup-failure/artifacts.json`: recovery state and remaining IDs.

`report.json` contains actual tool versions, source hashes, observed scenario
outcomes and evidence paths. `artifacts.json` preserves set_stats from the first
run; replay artifacts have a separate filename. Logs and Terraform state remain
local. Successful and cleanup-failure scenarios deliberately retain **mock-only**
state for inspection. Remove an individual evidence directory when no longer
needed; it contains no remote resource requiring destruction.

## Moving this scenario onto real AAP and TFE

The bootstrap now supports a separate **real AAP/TFE EC2 workflow** using
`scenario: ec2`. See [live setup and access](live-ec2.md). It is implemented but
not yet live-validated. The local command above still uses the explicit mock adapter.

Next delivery steps:

1. Supply an isolated AAP/controller and TFE/HCP Terraform environment, registry,
   reachable Git revision and scoped runtime credentials. Confirm versions.
2. Use the implemented `ec2_*` job templates and approval node. Validate artifact
   handoff from failed jobs and real platform statuses before claiming a live demo.
   The remote enterprise mocks use workflow artifacts, not the local filesystem
   ledger. A durable external service remains necessary for real quotas/leases.
3. Keep the dedicated workspace empty before provisioning. The new compensation
   path checks run/configuration/request ownership and applies a guarded destroy
   run. The original network cleanup still does not roll back applied resources.
4. Run `terraform/ec2-mock` remotely in TFE first. This proves remote orchestration
   without AWS charges. Only then introduce a separate AWS configuration and
   sandbox credentials, region, AMI, subnet, security groups and tagging contract.
5. Replace enterprise mock adapters individually with agreed AD, Infoblox and
   ServiceNow operations, real patching and a test email sink. Record each as
   live, mocked or untested. Confirm Windows/domain join is the intended AD action.
6. Capture AAP job IDs, real TFE run URLs and observed resource cleanup. Build
   the portal form and real approvals. Add strict requester separation only if
   The target operating model requires it; the fixture here provides no separation guarantee.

Production recovery after process termination, remote timeouts, controller
unavailability and partial Terraform apply remains additional work. Ansible
rescue handles failed tasks, not every process-kill or unreachable-host condition.

## Sources

- Ansible blocks and rescue: https://docs.ansible.com/projects/ansible/latest/playbook_guide/playbooks_blocks.html
- Terraform built-in state-only resource: https://developer.hashicorp.com/terraform/language/resources/terraform-data
- Original remote platform design: `docs/architecture.md`
