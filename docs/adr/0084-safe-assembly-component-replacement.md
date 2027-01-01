# ADR-0084: Safe Assembly Component Replacement with Joint Validation and Rollback

- **Status:** Accepted
- **Date:** 2027-01-01
- **Deciders:** Engineer / W.A.L.T.E.R.
- **Supersedes:** None
- **Extends:** [ADR-0078](0078-cross-document-links-and-references.md), [ADR-0080](0080-partial-document-promotion-and-guard.md)
- **Affected Modules:** `walter_bridge`, `walter_mcp`, `tests`, `docs`

## Context

In FreeCAD multi-file assemblies, iterating a part revision (`v1 -> v2`) by
deleting an `App::Link` and recreating it breaks every dependent
`Assembly::Joint` and `GroundedJoint`. Reassigning `App::Link.LinkedObject`
directly via `set_object_property` skips critical assembly safety checks:

1. **Silent `PartialDoc` links:** Replacing a link with a component from a
   partially loaded document (`doc.Partial == True`) can reference incomplete
   or uneditable geometry.
2. **False-green solver return codes (Spike #4, FreeCAD 26.3):** Verified
   empirically against FreeCAD 26.3 headless:
   - After promoting a `PartialDoc` in place via `App.openDocument(path)`
     (ADR-0080), updating `link.LinkedObject` followed by `doc.recompute()`
     and `assembly.solve(False)` updates `link.Shape` immediately **without**
     reloading the main assembly document.
   - However, when `joint.Detach1 = True` / `joint.Detach2 = True` (the mode
     used by `add_assembly_joint`) or when cached placements remain,
     `assembly.solve(False)` can still return `0` and
     `joint.State == ['Up-to-date']` even when a joint's `Reference2` points to
     a missing sub-element (for example, `Face5` on a 3-face cylinder, where
     `link.Shape.getElement("Face5")` raises `IndexError: Shape index 5 out of bound 3`).
   - For attached joints (`Detach1 == False` or `Detach2 == False`), calling
     `joint.Proxy.updateJCSPlacements(joint)` after `link.LinkedObject`
     reassignment and `document.recompute()` recomputes `Placement1`/`Placement2`
     from the new part's geometry before `assembly.solve(False)`.
   - Calling `assembly.solve(False)` when the replaced link has no dependent
     kinematic joints returns `-6` ("Assembly has no fixed part").
   - `document.abortTransaction()` + `restore_rollback_state()` cleanly
     reverts `link.LinkedObject`, `link.Shape`, and placements when the write
     handler raises `WalterRpcError`.
3. **Unchecked interference regressions:** A revision with identical sub-element
   names can still grow into a sibling component and introduce a new collision.

## Decision

1. **Extend `add_assembly_component` with zero new MCP tools (76 unique / 16 `local` unchanged):**
   - Add optional `replace_link_name: str | None = None` and
     `strict_joints: bool = True` parameters to `add_assembly_component` in both
     `walter_bridge.workbenches` and `walter_mcp.tools.modeling_workbenches`.
   - Keep `component_name` and `expected_revision` as the only required fields;
     default creation behavior (`replace_link_name=None`) is unchanged.
2. **Defense-in-depth `PARTIAL_DOCUMENT` guard:**
   - Reject `add_assembly_component` (both create and replace modes) with
     `PARTIAL_DOCUMENT` if either the target document or `source_document` has
     `is_partial_document(...) == True`, returning `recommended_rpc: "open_document"`
     and `role` (`"target_document"` or `"source_document"`).
3. **In-place replacement validation contract (`_replace_assembly_component`):**
   - Verify `replace_link_name` resolves to an `App::Link` belonging to
     `assembly`. Preserve existing `link.Label` unless `label` is explicitly
     supplied.
   - Collect all dependent joints in every `Assembly::JointGroup` under
     `assembly` (matching `ObjectToGround`, direct `(link, subs)` tuples, and
     dotted sub-paths containing `f"{link.Name}."`).
   - Record sibling `App::Link` interference volumes above
     `DEFAULT_INTERFERENCE_THRESHOLD` (`0.05 mm³`) before replacement.
   - Assign `link.LinkedObject = component`, run `document.recompute()`, and
     explicitly validate every referenced sub-element on `Reference1` and
     `Reference2` using `Shape.getElement(...)` (plus `ObjectToGround` link
     validity for grounded joints).
   - For non-grounded dependent joints whose references are valid, invoke
     `joint.Proxy.updateJCSPlacements(joint)` when available so attached joint
     coordinate systems track moved faces/edges before solving.
   - Invoke `assembly.solve(False)` only when at least one dependent kinematic
     (non-grounded) joint exists, skipping the solve under `strict_joints=True`
     when references are already broken. After solving, flag any dependent
     joint whose `State` contains `"error"` or `"invalid"`.
   - Compute new sibling interferences introduced by the replacement (peers not
     already colliding before replacement).
4. **Atomic rollback on `strict_joints=True`:**
   - When `strict_joints=True` and any dependent joint is broken, the solver
     returns a non-zero code, or a new interference is detected, restore
     `link.LinkedObject` and `link.Label` and raise `WalterRpcError("VERIFICATION_FAILED", ...)`
     with structured `data` (`rolled_back: True`, `dependent_joints`,
     `broken_joints`, `solver`, `new_interferences`, `previous_component_name`,
     `previous_source_doc_name`). Inside `BridgeDispatcher._execute_write`,
     this triggers `document.abortTransaction()` and `restore_rollback_state()`.
   - When `strict_joints=False`, commit the replacement and return full
     diagnostic metadata (`joints_valid`, `broken_joints`, `solver`,
     `new_interferences`, `interferences`, `has_new_interference`).

## Alternatives Considered

- **Add a new `replace_assembly_component` MCP tool:** Rejected to keep the core
  MCP tool count flat (76) and preserve the roadmap's zero-tool-growth policy.
- **Rely solely on `assembly.solve(False)` return code:** Rejected because
  Spike #4 proved detached joints (`Detach1/2=True`) can return `0` even when
  referenced sub-elements no longer exist on the replacement solid.
- **Delete and recreate the `App::Link`:** Rejected because it destroys
  dependent joint references and breaks co-editing history.

## Consequences

- **Positive:** Safe v1 → v2 part swaps preserve assembly joints, catch silent
  TNP breakages and new collisions, reject partial source documents upfront,
  and roll back atomically inside a single `WALTER:` undo transaction.
- **Negative / Trade-offs:** Checking pairwise sibling `Shape.common()` adds
  boolean overhead proportional to the number of sibling links in the assembly.
- **Mitigations:** Only pairs involving the replaced link are checked (O(N), not
  O(N²)), and shapes without solids are skipped.

## Verification & Acceptance Checks

- `tests/unit/test_client_server.py`: schema & forwarding checks for
  `replace_link_name` and `strict_joints` on `add_assembly_component`.
- `tests/unit/test_workbenches.py`: `PARTIAL_DOCUMENT` source guard, invalid
  `replace_link_name`/`strict_joints` validation, compatible replacement,
  strict rollback with `broken_joints`, and `strict_joints=False` diagnostics.
- `tests/headless/test_workbenches.py`: real FreeCAD tests for compatible
  v1 → v2 swap (detached and attached joints), new-interference rollback,
  incompatible-topology rollback (`box -> cylinder`), and cross-document swap
  with `PartialDoc` guard and in-place promotion (Spike #4).
- `uv run pytest tests/unit/ -q --tb=line` and `./scripts/verify_local.sh --summary`.
