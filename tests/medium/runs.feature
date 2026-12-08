Feature: Pipeline runs

  Background:
    Given fake runners are installed

  Scenario: A successful GitHub run
    Given a local project "demo" with a github pipeline
    When I start a run of the local project
    Then the response status is 202
    And the run finishes with status "success"
    And the run has jobs "ci.yml/build, ci.yml/test" all "success"
    And the run logs contain "hello from ci.yml/build"

  Scenario: A successful GitLab run is detected from the files
    Given a local project "glab" with a gitlab pipeline
    When I start a run of the local project
    Then the run finishes with status "success"
    And the run provider is "gitlab"

  Scenario: A failing run
    Given a local project "demo" with a github pipeline
    And the github runner fails
    When I start a run of the local project
    Then the run finishes with status "failed"
    And the run has jobs "ci.yml/build, ci.yml/test" with statuses "failed, skipped"

  Scenario: A tool error is reported as error
    Given a local project "demo" with a github pipeline
    And the github runner errors
    When I start a run of the local project
    Then the run finishes with status "error"
    And the run error mentions "tool exploded"

  Scenario: A crashing runner never kills the service
    Given a local project "demo" with a github pipeline
    And the github runner crashes
    When I start a run of the local project
    Then the run finishes with status "error"
    And the run error mentions "internal error"

  Scenario: Cancelling a running run
    Given a local project "demo" with a github pipeline
    And the github runner hangs
    When I start a run of the local project
    And the run is running
    And I cancel the run
    Then the response status is 200
    And the JSON field "status" equals "cancelled"
    And the runner was cancelled
    When I cancel the run
    Then the response status is 409

  Scenario: Retrying a run
    Given a local project "demo" with a github pipeline
    When I start a run of the local project
    And the run finishes with status "success"
    And I retry the run
    Then the response status is 202
    And the run number is 2

  Scenario: Runs of repositories are numbered per repository
    Given a local project "demo" with a github pipeline
    And a repository for the local project
    When I start a run of the repository
    And the run finishes with status "success"
    And I start a run of the repository
    Then the run number is 2
    And listing the runs of the repository returns 2 items

  Scenario: A checkout runs with its repository's settings
    Given a local project "demo" with a github pipeline
    And a repository for the local project
    And a local project "agent-clone" with a github pipeline
    When I start a run of the repository on the local project
    Then the response status is 202
    And the run belongs to the repository and runs the local project

  Scenario: A repository run on a checkout outside the local roots is refused
    Given a local project "demo" with a github pipeline
    And a repository for the local project
    When I POST a run of the repository with path "/etc"
    Then the response status is 403

  Scenario: Runs outside the local roots are refused
    When I POST "/api/runs" with {"path": "/etc"}
    Then the response status is 403

  Scenario: A source without a pipeline is rejected
    Given an empty local project "bare"
    When I start a run of the local project
    Then the response status is 422
    And the response detail mentions "no pipeline"

  Scenario: A run needs a source
    When I POST "/api/runs" with {}
    Then the response status is 422

  Scenario: Unknown runs return 404
    When I GET "/api/runs/nope"
    Then the response status is 404

  Scenario: Deleting a finished run
    Given a local project "demo" with a github pipeline
    When I start a run of the local project
    And the run finishes with status "success"
    And I delete the run
    Then the response status is 204
    When I GET the run
    Then the response status is 404

  Scenario: Clearing the history deletes finished runs only
    Given a local project "demo" with a github pipeline
    When I start a run of the local project
    And the run finishes with status "success"
    And I clear the run history with filter "status=failed"
    Then the response status is 200
    And the JSON field "deleted" equals 0
    When I clear the run history with filter "status=running"
    Then the JSON field "deleted" equals 0
    When I GET the run
    Then the response status is 200
    When I clear the run history with filter "status=success"
    Then the JSON field "deleted" equals 1
    When I GET the run
    Then the response status is 404

  Scenario: The event stream replays history and ends
    Given a local project "demo" with a github pipeline
    When I start a run of the local project
    And the run finishes with status "success"
    And I read the run event stream
    Then the stream contains events "run, log, end"

  Scenario: Statistics reflect finished runs
    Given a local project "demo" with a github pipeline
    When I start a run of the local project
    And the run finishes with status "success"
    And I GET "/api/stats"
    Then the JSON field "total_runs" equals 1
    And the JSON field "success_rate" equals 1.0
