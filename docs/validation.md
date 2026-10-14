# Validation evidence

Executed on 15 October 2026 in the local build workspace. No AAP or TFE endpoint or real credential was supplied.

| Check | Result |
| --- | --- |
| Bash wrapper and validation script syntax | Passed |
| YAML files and Terraform HCL parsing | Passed |
| Collection argument names against installed `ansible-doc -j` schemas | Passed |
| Unit and repository checks | 28 passed |
| Bootstrap, teardown and all seven runtime playbook syntax checks | All nine passed |
| Contract module through a real local Ansible play | Passed, two tasks, no changes |
| Recursive configuration loading for all three profiles | Passed, seven tasks per profile, no changes |
| Terraform native `fmt -check`, `init -backend=false`, `validate` | Passed |
| Actual local Terraform plan and apply | Passed |
| Identical second Terraform plan | Exit code 0, no changes |
| Separate Ansible processes for network, validation and evidence | Passed with serialized global artifacts |
| Local Terraform destroy and empty-state check | Passed |

Tools used: Python 3.13, ansible-core 2.18.14, awx.awx 24.6.1, HashiCorp collection source `c0a7a6121d8998230841178357299f7173691a9c` (declared 2.2.1), pytfe 1.4.1 and Terraform CLI 1.16.5. The target TFE configuration defaults to Terraform 1.11.4; that remote binary was not executed here.

The lifecycle test exposed numeric-to-text conversion across Ansible job boundaries; the repository enables native Jinja values and explicitly casts the VLAN. Profile execution also caught and corrected early evaluation of the controller environment before configuration loading. Both regressions are covered by the executable local checks.

## Still requires live acceptance

These are unexecuted acceptance steps, not claims of success:

1. Publish this source, pin its commit in configuration, build/publish the EE, and confirm the target AAP can pull both.
2. Bootstrap an empty, dedicated prefix. Verify organisation, project, inventory, credential/type, seven job templates, approval workflow, TFE project/workspace and five variables.
3. Rerun bootstrap with unchanged configuration. Verify unchanged IDs, no duplicate objects, no new TFE runs or configuration versions and no unintended mutations. Encrypted credentials should remain unchanged unless rotation is explicitly enabled.
4. Launch and approve. Verify the same Terraform run ID is planned and applied, the returned contract matches the request, and `demo_evidence` persists in AAP job artifacts.
5. Repeat the request. Confirm a no-change TFE plan is handled successfully without an unnecessary apply request.
6. Deny and expire approvals. Verify the pending plan is discarded and the workspace can accept another run. Cancel the whole workflow separately and rehearse manual TFE cleanup.
7. Attempt a bootstrap/teardown with a mismatched ownership marker in a disposable test environment; verify no writes occur. Test active-job and foreign-child guards.
8. Teardown with the matching UUID, then repeat teardown. Verify state resources, TFE workspace/project and known AAP child objects are absent, while the AAP organisation shell and shared dependencies remain.
9. If using the portal, validate its version-specific adapter and user RBAC separately.

Remote bootstrap/teardown idempotency, AAP gateway compatibility, EE build/run, TFE policy behaviour, approval RBAC and portal wiring have not been live-validated. Local fixtures and syntax checks are not substitutes for those results.
