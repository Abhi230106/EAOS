import { render, screen } from '@testing-library/react';
import { createElement } from 'react';
import { describe, expect, it } from 'vitest';
import { ReadableFindings } from '../components/Readable';
import { findingLines, formatScalar, humanize, reportMarkdown, type Explanation } from './readable';
import type { Run } from './types';

describe('readable formatting (formatting only, values unchanged)', () => {
  it('turns keys into labels', () => {
    expect(humanize('failing_tests')).toBe('Failing tests');
    expect(humanize('latency_p50')).toBe('Latency median');
    expect(humanize('privileged_without_mfa')).toBe('Privileged without MFA');
  });

  it('shows shares as percentages only when the key says so', () => {
    expect(formatScalar('pass_rate', 0.7778)).toBe('77.8%');
    expect(formatScalar('change_failure_rate', 0.3)).toBe('30%');
    expect(formatScalar('tests', 10)).toBe('10');
    expect(formatScalar('days', 0.5)).toBe('0.5');  // not a rate: left as is
    expect(formatScalar('x', true)).toBe('yes');
    expect(formatScalar('x', null)).toBe('—');
  });

  it('flattens findings into labelled lines', () => {
    const lines = findingLines({ failing_tests: ['a::x', 'b::y'], by_severity: { HIGH: 1 }, flaky: [] });
    expect(lines).toEqual(['Failing tests: a::x; b::y', 'By severity › HIGH: 1', 'Flaky: none']);
  });

  it('renders findings as rows instead of JSON', () => {
    render(createElement(ReadableFindings, { value: { decision: 'NO-GO', blocking_failures: ['no failing tests'] } }));
    expect(screen.getByText('Decision')).toBeInTheDocument();
    expect(screen.getByText('NO-GO')).toBeInTheDocument();
    expect(screen.getByText('Blocking failures')).toBeInTheDocument();
  });
});

const run = {
  id: 'r1', objective: 'Ship it?', planner: 'rule', state: 'SUCCEEDED', options: {}, error: null, created_at: '',
  started_at: 's', finished_at: 'f', active: false, dataset_id: null,
  tasks: [{ id: 't', task_key: 'tests', title: 'Tests', description: '', state: 'SUCCEEDED', required_capabilities: [],
    depends_on: [], inputs: {}, optional: false, attempt_count: 1, assigned_agent_id: null, assigned_agent_key: null,
    findings_kind: 'computed', error: null, started_at: null, finished_at: null,
    output: { summary: '10 tests: 2 failed', findings: { failed: 2 } } }],
} as unknown as Run;

describe('run report', () => {
  it('has the computed results and no AI section when nothing was explained', () => {
    const md = reportMarkdown(run, null);
    expect(md).toContain('## Results by step (computed by the agents)');
    expect(md).toContain('10 tests: 2 failed');
    expect(md).toContain('- Failed: 2');
    expect(md).not.toContain('AI-written)');
  });

  it('marks AI text and lists unverified numbers', () => {
    const exp: Explanation = {
      findings_kind: 'model_generated', model: 'm', provider: 'p', latency_ms: 1, generated_at: '',
      disclaimer: 'Written by an AI model.', tasks_not_explained: [], unverified_numbers: ['99'],
      explanation: { headline: 'Do not ship.', overview: 'Two tests fail.', next_steps: ['Fix the tests.'],
        tasks: [{ task_key: 'tests', what_was_checked: 'Tests.', what_was_found: '2 of 10 failed.', why_it_matters: 'Bugs.' }] },
    };
    const md = reportMarkdown(run, exp);
    expect(md).toContain('## Plain-language summary (AI-written)');
    expect(md).toContain('**Do not ship.**');
    expect(md).toContain('1. Fix the tests.');
    expect(md).toContain('Unverified numbers in this text: 99');
    expect(md).toContain('*In plain language (AI-written):* 2 of 10 failed. Bugs.');
  });
});
