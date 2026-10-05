Feature: Repositories

  Scenario: Registering a GitHub repository by URL
    When I create a repository from {"url": "https://github.com/acme/widgets.git", "branches": ["main", "dev"]}
    Then the response status is 201
    And the JSON field "id" equals "acme-widgets"
    And the JSON field "kind" equals "git"
    And the JSON field "name" equals "acme/widgets"
    And the JSON field "auto_run" equals true

  Scenario: Ids are made unique
    Given a repository from {"url": "https://github.com/acme/widgets"}
    When I create a repository from {"url": "https://github.com/acme/widgets.git"}
    Then the JSON field "id" equals "acme-widgets-2"

  Scenario: Registering a local repository below a root
    Given a local project "demo" with a github pipeline
    When I register the local project as a repository
    Then the response status is 201
    And the JSON field "kind" equals "local"

  Scenario: Local paths outside the roots are refused
    When I create a repository from {"path": "/etc"}
    Then the response status is 403

  Scenario: A git repository needs a valid URL
    When I create a repository from {"kind": "git", "url": "not-a-url"}
    Then the response status is 422

  Scenario: Updating a repository
    Given a repository from {"url": "https://github.com/acme/widgets", "id": "w"}
    When I PATCH "/api/repositories/w" with {"follow_mode": "commits", "follow_authors": ["me@x.io"], "auto_run": false}
    Then the response status is 200
    And the JSON field "follow_mode" equals "commits"
    And the JSON field "follow_authors" equals ["me@x.io"]

  Scenario: Deleting a repository
    Given a repository from {"url": "https://github.com/acme/widgets", "id": "w"}
    When I DELETE "/api/repositories/w"
    Then the response status is 204
    When I GET "/api/repositories/w"
    Then the response status is 404

  Scenario: Duplicate explicit ids conflict
    Given a repository from {"url": "https://github.com/acme/widgets", "id": "w"}
    When I create a repository from {"url": "https://github.com/acme/other", "id": "w"}
    Then the response status is 409

  Scenario: Previewing the pipeline of a local repository
    Given a local project "demo" with a gitlab pipeline
    And a repository for the local project
    When I GET the pipeline of the repository
    Then the response status is 200
    And the JSON field "provider" equals "gitlab"
    And the JSON field "jobs.0.id" equals "build-job"

  Scenario: Detecting a pipeline without registering anything
    Given a local project "demo" with a github pipeline
    When I POST "/api/detect" for the local project
    Then the response status is 200
    And the JSON field "workflows.0.name" equals "CI"
