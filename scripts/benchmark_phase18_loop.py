"""Controlled fake-provider benchmark; never model or Windows acceptance."""
from __future__ import annotations

import argparse
import importlib.util
import json
from pathlib import Path
import statistics
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

def benchmark(trials=5, baseline_source=None):
    if baseline_source:
        import agent
        # Load the preserved dirty pre-edit implementation without modifying it.
        for name in ('agent.computer_use_runtime', 'agent.desktop_session'):
            spec = importlib.util.spec_from_file_location(name, Path(baseline_source) / (name.replace('.', '/') + '.py'))
            module = importlib.util.module_from_spec(spec)
            sys.modules[name] = module
            spec.loader.exec_module(module)
            setattr(agent, name.rsplit('.', 1)[1], module)
    from pytest import MonkeyPatch
    from brain.native_fc import ModelTurn
    from tests.test_desktop_session import setup, click_turn
    from tests.conftest import _auto_register_test_capabilities, never_the_real_database
    database = never_the_real_database.__wrapped__()
    next(database)
    capabilities = _auto_register_test_capabilities.__wrapped__()
    next(capabilities)
    results = []
    for trial in range(trials):
        with MonkeyPatch.context() as patch:
            fixture = setup.__wrapped__(patch)
            env = next(fixture)
            requests = []
            def model(_system, messages, _tools):
                images = [part['image_url']['url'] for m in messages
                          if isinstance(m.get('content'), list)
                          for part in m['content'] if part.get('type') == 'image_url']
                requests.append({'images': len(images), 'image_url_bytes': sum(len(x) for x in images)})
                return click_turn() if len(requests) == 1 else ModelTurn(text='Done')
            env.model.generate_with_tools.side_effect = model
            started = time.perf_counter()
            try:
                view = env.service.start('Click center once', auto_run=False)
                env.service._runtime.completion_verifier = lambda _: env.click.calls == [(50, 30)]
                for _ in range(2):
                    view = env.service.advance(view['run_id'])['run']
                results.append({'trial': trial + 1, 'elapsed_ms': round((time.perf_counter() - started) * 1000, 3),
                    'success': view['goal_verified'] and env.click.calls == [(50, 30)],
                    'actions': len(env.click.calls), 'captures': env.capture.capture.call_count,
                    'requests': requests, 'metrics': view.get('performance')})
            finally:
                try:
                    next(fixture)
                except StopIteration:
                    pass
    next(database, None)
    next(capabilities, None)
    return {'provider': 'controlled_fake', 'model': 'one-click-then-final',
            'isolated_database': True, 'screen_size': [100, 60], 'settle_seconds': 0,
            'synthetic_api': True, 'physical_acceptance': False, 'trials': results,
            'completion_rate': sum(x['success'] for x in results) / trials,
            'median_elapsed_ms': statistics.median(x['elapsed_ms'] for x in results),
            'image_url_bytes': sum(r['image_url_bytes'] for x in results for r in x['requests']),
            'interventions': 0}


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', required=True)
    parser.add_argument('--baseline-source', help='Read preserved pre-edit files from this backup directory')
    args = parser.parse_args()
    result = benchmark(baseline_source=args.baseline_source)
    Path(args.output).write_text(json.dumps(result, indent=2) + '\n', encoding='utf-8')
    print(json.dumps({k: v for k, v in result.items() if k != 'trials'}))
