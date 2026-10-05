Feature: System and setup status

  Scenario: The service reports its health
    When I GET "/alive"
    Then the response status is 204

  Scenario: System info lists tools and directories
    When I GET "/api/system"
    Then the response status is 200
    And the system info lists the workspace below the data directory

  Scenario: Setup status of a fresh install
    When I GET "/api/setup/status"
    Then the response status is 200
    And the JSON field "completed" equals false
    And the JSON field "steps.repositories" equals false
    And the JSON field "steps.workspace" equals true

  Scenario: Setup status turns completed after the wizard patched the setting
    Given I PATCH settings with {"setup.completed": true}
    When I GET "/api/setup/status"
    Then the JSON field "completed" equals true
