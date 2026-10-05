Feature: Settings

  Scenario: Listing the editable settings
    When I GET "/api/settings"
    Then the response status is 200
    And the settings include the key "runner.max_concurrent_runs" in group "Runner"

  Scenario: Changing a setting
    When I PATCH settings with {"runner.keep_runs": 25}
    Then the response status is 200
    And the setting "runner.keep_runs" has value 25

  Scenario: Invalid values are rejected
    When I PATCH settings with {"runner.keep_runs": 0}
    Then the response status is 422
    And the response detail mentions "at least"

  Scenario: Unknown keys are rejected
    When I PATCH settings with {"nope": 1}
    Then the response status is 422

  Scenario: Read-only keys are locked
    When I PATCH settings with {"paths.data_dir": "/elsewhere"}
    Then the response status is 409

  Scenario: Secrets are never returned
    When I PATCH settings with {"git.token": "ghp_secret"}
    Then the response status is 200
    And the secret "git.token" is masked but reported as set
