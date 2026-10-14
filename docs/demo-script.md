# Workshop script

## Rehearsal

Bootstrap the dedicated environment and confirm SCM sync and the EE image pull succeed. Assign workflow execution and approval permissions to appropriate workshop identities. Run the live checklist in `validation.md`, including approval rejection and a repeat bootstrap. Ensure the TFE queue is clear and there are no competing workspace writers.

Say at the start: “This demonstrates the operating process using a no-cloud Terraform resource. The switch configuration is simulated.”

## Demonstration, approximately ten minutes

1. Show the service parameters in the AAP inventory: service name, environment, VLAN and subnet. Explain that these are governed defaults for this service.
2. Launch `<prefix>-network-service` and enter a change reference. If an existing portal adapter is wired, start there; otherwise use AAP's native workflow launch form.
3. Show precheck verifying ownership, execution mode and disabled auto-apply. This is the point at which invalid requests stop.
4. Open the plan job artifacts and copy `demo_run_id`. Open that exact run in TFE and inspect the Terraform plan. Explain which values will be passed back to Ansible.
5. Pause on the AAP approval node. State: “The portal is the front door; AAP owns the operating process; Terraform owns the declarative state.” Approve only after inspecting the run.
6. Show apply operating on the same run ID. Show `demo_tf_output`, then the simulated configuration in `demo_network_state`.
7. Open the evidence job artifacts and show `demo_evidence`: change reference, run/configuration IDs, contract, simulated configuration and validation checks. State explicitly that no live ping or switch write occurred.
8. Repeat the same change reference to show a no-change Terraform plan. Use a different change reference if you want a visible update in the contract.

## Failure demonstration

Launch another request and deny approval. Show the cleanup node discarding the pending TFE plan, and confirm the workspace queue is usable. A workflow cancellation can stop its cleanup node too; inspect/discard that run manually in TFE before the next demonstration.

## Close

Explain what changes for a real network service: provider-backed infrastructure, tightly scoped credentials, vendor configuration and live connectivity/compliance tests. The approval, run correlation and evidence structure remain.

Teardown after the workshop using the same config and owner UUID. Confirm the TFE workspace/project and AAP demo child objects are gone. The AAP organisation shell remains for audit and can be removed manually if appropriate.
