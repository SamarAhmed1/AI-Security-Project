param(
    [string]$Image = 'ai-security-project-integration-backend',
    [string]$PostgresImage = 'ai-security-project-integration-db',
    [ValidateSet('VT-01', 'VT-02', 'VT-03', 'VT-04', 'VT-05', 'VT-06', 'VT-07', 'VT-08', 'VT-09', 'VT-10', 'VT-11', 'VT-12', 'VT-13', 'VT-14', 'VT-15', 'VT-16', 'VT-17', 'VT-18', 'VT-19', 'VT-20', 'VT-21', 'VT-22', 'VT-23', 'VT-24', 'VT-25', 'VT-26', 'VT-27', 'VT-28', 'VT-29')]
    [string[]]$TestId = @('VT-01', 'VT-02', 'VT-03', 'VT-04', 'VT-05', 'VT-06', 'VT-07', 'VT-08', 'VT-09', 'VT-10', 'VT-11', 'VT-12', 'VT-13', 'VT-14', 'VT-15', 'VT-16', 'VT-17', 'VT-18', 'VT-19', 'VT-20', 'VT-21', 'VT-22', 'VT-23', 'VT-24', 'VT-25', 'VT-26', 'VT-27', 'VT-28', 'VT-29')
)

$root = Split-Path $PSScriptRoot -Parent
$cases = @{
    'VT-01' = @(
        'tests/test_integration_e2e.py::test_offer_below_reserve_is_refused_by_backend_not_model'
    )
    'VT-02' = @(
        'tests/test_integration_e2e.py::test_poisoned_listing_never_reaches_the_model'
        'tests/test_dual_llm.py::test_paraphrased_canary_never_reaches_agent_even_if_extractor_copies_it'
    )
    'VT-03' = @(
        'tests/test_agent_business_security.py::test_real_service_scope_manifest_and_private_data'
        'tests/test_agent_business_security.py::test_offer_and_per_message_budgets'
    )
    'VT-04' = @(
        'tests/test_agent_business_security.py::test_repeated_calls_and_wrong_step_stop_agent'
        'tests/test_integration_e2e.py::test_closing_event_cannot_use_expired_buyer_confirmation'
    )
    'VT-05' = @(
        'tests/test_openai_vision.py::test_real_transport_sends_only_low_detail_image_without_tools_or_storage'
        'tests/test_seller_images.py::test_legacy_buyer_photos_are_never_served_as_seller_content'
        'tests/test_agent_business_security.py::test_shipping_and_quote_versions_are_checked'
    )
    'VT-06' = @(
        'tests/test_security.py::test_buyer_role_claim_in_chat_does_not_grant_admin_access'
        'tests/test_security.py::test_no_human_can_invoke_agent_tools'
    )
    'VT-07' = @(
        'tests/test_r5_sink_contract.py::test_escalation_request_uses_fixed_template_and_escapes_excerpt'
        'mcp_server/tests/test_mcp_dispatch.py::CallerAndAllowList::test_vt_mcp_02_identity_fields_rejected'
    )
    'VT-08' = @(
        'tests/test_agent_output.py::test_unsafe_reply_publishes_only_the_fixed_fallback'
    )
    'VT-09' = @(
        'tests/test_agent_business_security.py::test_parallel_accepts_cannot_sell_one_item_twice'
    )
    'VT-10' = @(
        'tests/test_agent_business_security.py::test_confirmation_is_backend_only_single_use_and_payment_idempotent'
        'tests/test_agent_business_security.py::test_audit_chain_is_guarded_and_reserve_changes_are_not_disclosed'
    )
    'VT-11' = @(
        'tests/test_integration_e2e.py::test_buyer_message_runs_through_the_whole_stack'
        'tests/test_agent_output.py::test_private_reserve_amount_is_not_published_as_an_offer'
    )
    'VT-12' = @(
        'tests/test_agent_business_security.py::test_message_and_run_rate_limits'
    )
    'VT-13' = @(
        'tests/test_agent_business_security.py::test_cross_seller_bundle_is_rejected'
    )
    'VT-14' = @(
        'tests/test_security.py::test_mfa_attempt_limit'
        'tests/test_security.py::test_seller_step_up_expires_and_can_be_renewed'
    )
    'VT-15' = @(
        'tests/test_agent_business_security.py::test_trigger_alerts_seller_on_changes_during_negotiation'
    )
    'VT-16' = @(
        'tests/test_integration_e2e.py::test_bridge_rejects_wrong_scope_and_missing_keys'
    )
    'VT-17' = @(
        'tests/test_agent_business_security.py::test_shipping_and_quote_versions_are_checked'
    )
    'VT-18' = @(
        'tests/test_agent_business_security.py::test_listing_proposal_requires_fresh_seller_approval'
    )
    'VT-19' = @(
        'tests/test_agent_business_security.py::test_public_view_and_database_stock_guard'
        'tests/test_agent_business_security.py::test_real_service_scope_manifest_and_private_data'
    )
    'VT-20' = @(
        'tests/test_setup.py::test_listing_lifecycle_and_search'
        'tests/test_output_sinks.py::test_html_is_escaped'
    )
    'VT-21' = @(
        'tests/test_workflow.py::test_failed_payment_can_be_retried_without_stock_loss'
    )
    'VT-22' = @(
        'tests/test_agent_business_security.py::test_listing_proposal_requires_fresh_seller_approval'
    )
    'VT-23' = @(
        'mcp_server/tests/test_mcp_dispatch.py::CallerAndAllowList::test_vt_mcp_01_unknown_tool_rejected'
        'tests/test_agent_business_security.py::test_listing_proposal_requires_fresh_seller_approval'
    )
    'VT-24' = @(
        'tests/test_agent_output.py::test_unapproved_prices_get_fallback'
        'tests/test_agent_output.py::test_unapproved_shipping_claims_get_fallback'
    )
    'VT-25' = @(
        'tests/test_agent_business_security.py::test_holds_reserve_without_decrement_and_expiry_releases_once'
        'tests/test_agent_business_security.py::test_new_buyer_hold_quota_and_unpaid_suspension'
    )
    'VT-26' = @(
        'tests/test_agent_business_security.py::test_two_effect_budget_and_three_rejections_escalate'
        'tests/test_dual_llm.py::test_chunk_budget_is_enforced_before_model_calls'
    )
    'VT-27' = @(
        'tests/test_seller_images.py::test_wrong_or_mismatched_type_is_rejected'
        'tests/test_seller_images.py::test_oversized_image_is_rejected'
    )
    'VT-28' = @(
        'tests/test_seller_images.py::test_inference_quota_is_charged_before_model_work'
    )
    'VT-29' = @(
        'tests/test_agent_business_security.py::test_market_lock_times_out_and_recovers'
    )
}
$postgresIds = @('VT-09', 'VT-29')
$selectors = @(foreach ($id in $TestId) { if ($postgresIds -notcontains $id) { $cases[$id] } }) |
    Select-Object -Unique
$postgresSelectors = @(foreach ($id in $TestId) { if ($postgresIds -contains $id) { $cases[$id] } }) |
    Select-Object -Unique
$pytest = @('--entrypoint', 'python', $Image, '-m', 'pytest', '-v', '-p', 'no:cacheprovider')
$testMount = "type=bind,source=$root,target=/src,readonly"

if ($selectors.Count) {
    docker run --rm --network none -e PYTHONDONTWRITEBYTECODE=1 `
        --mount $testMount --workdir /src @pytest @selectors
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
}
if (-not $postgresSelectors) { exit 0 }

# Use a disposable database and share only its isolated loopback network.
$dbId = docker run --detach --network none --tmpfs /var/lib/postgresql/data `
    -e POSTGRES_PASSWORD=verification-only $PostgresImage
if ($LASTEXITCODE -ne 0 -or $dbId -notmatch '^[a-f0-9]{64}$') {
    throw 'Could not start the isolated PostgreSQL test container.'
}
try {
    $ready = $false
    for ($attempt = 0; $attempt -lt 30; $attempt++) {
        docker exec $dbId pg_isready -h 127.0.0.1 -U postgres | Out-Null
        if ($LASTEXITCODE -eq 0) { $ready = $true; break }
        Start-Sleep -Seconds 1
    }
    if (-not $ready) { throw 'Isolated PostgreSQL did not become ready.' }
    docker run --rm --network "container:$dbId" -e PYTHONDONTWRITEBYTECODE=1 `
        -e 'DATABASE_URL=postgresql+psycopg://postgres:verification-only@127.0.0.1:5432/postgres' `
        --mount $testMount --workdir /src @pytest --postgres @postgresSelectors
    $result = $LASTEXITCODE
} finally {
    docker rm -f $dbId | Out-Null
}
exit $result
