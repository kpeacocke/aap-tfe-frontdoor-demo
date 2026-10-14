# Architecture and decisions

## Boundaries

```mermaid
flowchart TD
    B[Bootstrap machine] --> A[AAP objects and encrypted runtime credential]
    B --> T[TFE project, workspace and default variables]
    P[Existing Automation Portal: optional adapter] --> W[AAP workflow]
    W --> C[Precheck]
    C --> PL[TFE configuration upload and plan]
    PL --> G[AAP approval]
    G --> AP[Apply exact approved run]
    AP --> N[Simulated network configuration]
    N --> V[Independent contract validation]
    V --> E[AAP evidence artifacts]
    G -->|Denied or expired| X[Discard pending TFE plan]
```

The bootstrap has no steady-state role. AAP checks out an immutable Git revision and uses an execution environment containing the Python SDK and collections. TFE executes the uploaded Terraform configuration remotely. Job boundaries carry JSON artifacts through global, non-aggregating `set_stats`; temporary EE files are never used for cross-job persistence.

## v0.1 service

One prefix and owner UUID identify one AAP organisation/workflow and one TFE project/workspace. The service is defined in configuration. Only the change reference is exposed through the workflow survey. General multi-service tenancy, arbitrary provider selection, validate-only portal branching and physical network transport are outside v0.1.

Terraform's built-in `terraform_data.network_service` persists a contract containing network name, VLAN, subnet, gateway, service IP, environment and change reference. The Ansible network stage renders simulated device configuration into artifacts. Validation independently derives expected addresses and configuration from the request, rejecting altered outputs or drift. This proves orchestration and data contracts; it proves neither connectivity nor vendor command correctness.

## Approval, concurrency and failure

The plan is an applyable run with auto-apply disabled, not a speculative plan. Its ID and configuration version are published before polling so failure cleanup can locate it. Approval precedes applying that exact run; apply rechecks workspace, configuration version, mode and confirmability. A no-change plan skips the apply request and uses existing state outputs. The current-run check detects intervening runs before output retrieval.

AAP simultaneous workflows are disabled. Do not write to the workspace directly, clone this workflow against the same workspace or grant workshop users standalone apply-template execution. AAP's approval boundary relies on its RBAC; a template administrator or holder of the TFE token can bypass it. Configure workflow execute and approval roles using your existing identity governance. The repository creates no users or broad role grants.

Failed plan/apply/validation stages and denied/expired approvals route to cleanup. Cleanup discards or requests cancellation only for the originating run in the expected workspace. Already applied state is retained for diagnosis. Cancellation can be asynchronous; a cancelled whole AAP workflow may prevent cleanup from running. Inspect and discard/cancel the displayed run in TFE before a retry. No automatic rollback or policy override is attempted. A new change reference is a new run; retrying bootstrap creates no runs.

## Ownership and deletion

Names have a dedicated prefix; descriptions contain `frontdoor-demo:v0.1:<owner UUID>`. Both must match before bootstrap adopts or teardown removes objects. Checks paginate with a bound, reject off-origin continuation URLs and reject name collisions. AAP organisation children and TFE project workspaces must be the expected set. Unexpected inventory children or workflow nodes block changes. Ownership markers prevent accidents; they are not access controls against administrators.

Teardown requires the exact UUID again through `DEMO_DESTROY_OWNER`, destroys only the dedicated workspace resources and uses the collection's non-force safe delete. AAP organisation shells are retained to avoid deleting memberships or history. Teardown is deliberately not an organisation-wide prefix wildcard delete. Remote operations are not transactional; a partial failure is repaired by rerunning after resolving the reported blocker. Do not run bootstrap and teardown concurrently.

## Collections and inspected schemas

- `awx.awx` 24.6.1, public upstream controller modules. Uses `CONTROLLER_OPTIONAL_API_URLPATTERN_PREFIX` to select gateway/direct-controller paths. Source inspected at [AWX 24.6.1](https://github.com/ansible/awx/tree/24.6.1/awx_collection). Certified `ansible.controller`/`ansible.platform` can be evaluated later with an entitled Automation Hub and target-version validation; FQCN replacement alone is not claimed equivalent.
- `hashicorp.terraform`, source revision `c0a7a6121d8998230841178357299f7173691a9c`, declares 2.2.1. That version was unavailable from public Galaxy during this build, so both collection requirement files pin the exact [inspected source](https://github.com/hashicorp/terraform-ansible-collection/tree/c0a7a6121d8998230841178357299f7173691a9c). No floating branch is installed.
- `pytfe` 1.4.1 and `ansible-core` 2.18.14 are pinned. These are tested implementation choices, not a claim of newest supported releases. Transitive Python dependencies and the example EE base-image tag are not a complete supply-chain lock; pin your produced EE digest.
- Read-only guard and run-status calls use the documented [Projects API](https://developer.hashicorp.com/terraform/cloud-docs/api-docs/projects), [Workspaces API](https://developer.hashicorp.com/terraform/cloud-docs/api-docs/workspaces) and [Runs API](https://developer.hashicorp.com/terraform/cloud-docs/api-docs/run). Mutations use collection modules.

`ansible-doc -j` schemas are checked by the test suite for every collection module argument. The API adapter is small and read-only, but its target AAP/TFE version compatibility still requires live acceptance. AAP platform identity and EE provisioning remain prerequisites.

## Portal

`config/portal.yml` is a mapping contract, deliberately not a guessed portal template schema. An existing Automation Portal adapter should resolve the workflow, launch it as the user with only the allowed survey field, and link approval/status/evidence. It must not expose platform credentials or arbitrary extra variables. No portal installation or version-specific registration is performed.

## Extending to AWS later

A future AWS path should replace the Terraform service-contract producer with a real VPC/subnet/service output implementation, use workload identity, and replace the simulated Ansible device adapter with a bounded vendor implementation and live checks. Add explicit account, region, scope, cost and cleanup tests before enabling that path. Do not present v0.1's simulation as AWS or network-device validation.
