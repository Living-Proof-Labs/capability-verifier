# Guides

Choose the task you want to reproduce. The canonical instructions remain in
Start here; these links open the relevant section in this manual.

- [Verify a controller in simulation](https://docs.livingprooflabs.com/quickstart.html):
  run the Unitree G1 stock controller through walk-hallway, 20 seeded trials.
- [Evaluate current evidence](../README.md#evaluate-current-evidence): run only
  the declared evaluators, or validate evidence with no grade.
- [Verify the installed consumer path](../README.md#verify-this-checkout):
  exercise synthetic PASS/FAIL and operational refusals with retained evidence.
- [Understand the breaking migration](declared-evaluators.md): distinguish current
  output from removed built-in grading and pending publisher integration.
- [Read the verification locks](locks.md): the robot lock `livingproof-verification-lock/1.0.0`,
  the caller locks `0.1.0` and `0.2.0`, and the checks that refuse a mismatched pin.

Related reading: [reporter manual](https://docs.livingprooflabs.com/livingproof-capability-report/)
and [capability specification manual](https://docs.livingprooflabs.com/robot-capability-specs/).
Their current explanations aid discovery; the commands above keep exact released
versions. The consumer smoke uses recorded fixtures; the Quickstart runs a simulator.
