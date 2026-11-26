"""mmQC's side of the agentic harness: the benchmark, the runs, the views.

The harness itself -- skills, pinning, runtime assembly, sessions, rendering
-- is :mod:`mmqc_harness`, which applications install too. What stays
here is mmQC's: the benchmark adapter (:mod:`.benchmark`), benchmark runs with
arms and replicates (:mod:`.runner`) and the generated checklist views
(:mod:`.views`). Every provider, OpenAI included, runs through
:func:`mmqc_harness.session.session_client`.

Deliberately empty of re-exports, so that an import line names the layer
being used.
"""
