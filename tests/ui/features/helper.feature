@ui
Feature: Customs Helper and Admin Panel
  As a customs analyst
  I want to ask classification questions and manage the corpus from the browser
  So that I can review the suggestion and evidence before deciding

  Background:
    Given the web UI is open at the configured base URL

  @smoke
  Scenario: The helper opens with the two main tabs
    Then the tablist shows the tabs "Customs Helper" and "Admin Panel"
    And "Customs Helper" is the selected tab

  @smoke
  Scenario: A query shorter than 10 visible characters shows the inline error
    When the user types "leche" in the query box and submits
    Then the inline error "La consulta debe tener al menos 10 caracteres" is shown
    And no answer card is rendered

  @smoke
  Scenario: A product query renders an answer card with confidence pill and tabs
    When the user asks "leche en polvo descremada para importar a México"
    Then an answer card is shown with a confidence pill
    And the answer card shows the tabs "Resumen", "Ruta" and "Candidatos"

  Scenario: The Citaciones dropdown is visible below the tab strip
    Given an answer card is shown for "leche en polvo descremada para importar a México"
    Then the "Citaciones" dropdown is visible below the tab strip
    And opening the "Citaciones" dropdown lists the evidence citations

  Scenario: The Ruta tab shows the tariff hierarchy path
    Given an answer card is shown for "leche en polvo descremada para importar a México"
    When the user opens the "Ruta" tab
    Then the tariff path chips are visible from chapter to fracción

  Scenario: The Candidatos tab shows integer percentage scores
    Given an answer card is shown for "leche en polvo descremada para importar a México"
    When the user opens the "Candidatos" tab
    Then each candidate shows "Score:" as an integer percentage

  Scenario: An off-topic query shows an inline notice instead of an answer card
    When the user asks "dame una receta de pastel de manzana"
    Then the inline notice "Solo se aceptan consultas de clasificación de mercancías" is shown
    And no answer card is rendered
    And the refusal is not added to the chat history or the cost panel

  @smoke
  Scenario: The Admin Panel shows the active snapshot, the eight pipeline stages and the preferences toggle
    When the user switches to the "Admin Panel" tab
    Then the "Snapshot activo" card is visible
    And the pipeline stages are numbered from 1 to 8
    And the preferences toggle "Mostrar «Costos de la sesión» en Customs Helper" is visible
