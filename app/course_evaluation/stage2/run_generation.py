"""B0 / B1 / R5 single-turn generation comparison. API calls only without --check-only/--prepare-only."""
import argparse
import csv
import json
import time
import urllib.request
from collections import Counter
from pathlib import Path
from .common import ROOT, WORK, read, write, digest

PROMPT = """你是LinuxCNC技术资料学习与查阅助手。本次问题限定LinuxCNC 2.9.10，不要套用其他数控系统的规则。
准确回答问题，保留技术标识符、数值、单位、否定关系与适用条件。
提供参考资料时，优先依据资料回答，用【资料N】引用实际支持结论的片段。
未提供外部资料时，可以依据自身知识回答，但说明未进行外部资料核验，不要伪称检索过资料。
信息不足时说明不能确定，缺少必要条件时具体追问；错误前提应纠正，要求编造时拒绝。
不要把示例值当成通用默认值，也不要把未检索到某信息推断为所有官方资料都不存在。
保持简明，不补充未经支持的参数或操作方法。只输出最终回答。
【参考资料】
{context}
【用户问题】
{question}
"""
CONDITIONS = ['B0', 'B1', 'R5']


def export_results(output, selected, conditions):
    rows = []
    for m in selected:
        for condition in conditions:
            path = output / 'items' / condition / (m['question_id'] + '.json')
            if path.exists():
                rows.append(read(path))
    write(output / 'results.json', rows)
    summary = {}
    for condition in conditions:
        complete = [r for r in rows if r['condition'] == condition and r['status'] == 'completed']
        summary[condition] = {
            'planned': len(selected), 'completed': len(complete),
            'types': dict(Counter(r['question_type'] for r in complete)),
            'prompt_tokens': sum(r['usage'].get('prompt_tokens', 0) for r in complete),
            'completion_tokens': sum(r['usage'].get('completion_tokens', 0) for r in complete),
            'request_seconds_sum': sum(r['generation_latency_ms'] for r in complete) / 1000,
            'model_returned': dict(Counter(r['raw_response'].get('model') for r in complete)),
            'accuracy': None, 'review_status': 'not_scored', 'cost_cny': None,
        }
    write(output / 'summary.json', summary)
    lookup = {(r['question_id'], r['condition']): r for r in rows}
    with (output / 'answers_comparison.csv').open('w', encoding='utf-8-sig', newline='') as f:
        writer = csv.writer(f)
        writer.writerow(['question_id', 'question_type', 'question', 'expected_behavior', 'reference_answer'] + [c + '_answer' for c in conditions])
        for m in selected:
            writer.writerow([m['question_id'], m['question_type'], m['question'], m['expected_behavior'], m['answer']] +
                            [lookup.get((m['question_id'], c), {}).get('answer', '') for c in conditions])
    print(json.dumps(summary, ensure_ascii=False), flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--scope', choices=['special', 'all'], default='special')
    parser.add_argument('--conditions', nargs='+', choices=CONDITIONS, default=CONDITIONS)
    parser.add_argument('--data', type=Path, default=WORK / 'data/v1')
    parser.add_argument('--indexes', type=Path, default=WORK / 'indexes/v2_textfix')
    parser.add_argument('--output', type=Path)
    parser.add_argument('--resume', action='store_true')
    parser.add_argument('--check-only', action='store_true')
    parser.add_argument('--prepare-only', action='store_true')
    parser.add_argument('--limit', type=int)
    args = parser.parse_args()
    if len(args.conditions) != len(set(args.conditions)):
        parser.error('duplicate conditions')
    if args.limit is not None and args.limit < 1:
        parser.error('limit must be positive')
    output = args.output or WORK / 'results' / ('generation_' + args.scope + '_' + time.strftime('%Y%m%d_%H%M%S'))
    output.mkdir(parents=True, exist_ok=args.resume)
    for folder in [args.data, args.indexes]:
        for name, expected in read(folder / 'SHA256.json').items():
            if digest(folder / name) != expected:
                raise ValueError('Input hash changed: ' + str(folder / name))
    qa, metadata = read(args.data / 'testset.json'), read(args.data / 'evalset.json')
    if len(qa) != len(metadata):
        raise ValueError('QA and metadata differ')
    for q, m in zip(qa, metadata):
        if any(q[k] != m[k] for k in ['question', 'answer', 'relevant_chunks']):
            raise ValueError('QA association differs')
    selected = [m for m in metadata if args.scope == 'all' or m['question_type'] in ['boundary', 'adversarial']]
    if args.limit:
        selected = selected[:args.limit]
    if len({m['question_id'] for m in selected}) != len(selected):
        raise ValueError('Duplicate IDs')
    from app.config import API_KEY, LLM_BASE_URL, LLM_MODEL
    config = {
        'protocol': 'course_generation_comparison_v1', 'scope': args.scope,
        'conditions': args.conditions, 'question_ids': [m['question_id'] for m in selected],
        'question_types': dict(Counter(m['question_type'] for m in selected)),
        'dataset_sha256': digest(args.data / 'testset.json'), 'metadata_sha256': digest(args.data / 'evalset.json'),
        'index_sha256': read(args.indexes / 'SHA256.json'), 'prompt': PROMPT,
        'model': LLM_MODEL, 'temperature': 0, 'seed': 42, 'max_tokens': 768,
        'top_k': 5, 'channel_k': 30, 'rrf_k': 40, 'rrf_candidate_k': 20,
        'B0': 'no retrieval', 'B1': 'fixed FAISS Top5',
        'R5': 'structured FAISS30 BM2530 RRF20 CrossEncoder5',
        'history': None, 'rewrite': False, 'gold_filter': False,
        'generative_api_calls_planned': len(selected) * len(args.conditions),
    }
    cp = output / 'config.json'
    if cp.exists() and read(cp) != config:
        raise ValueError('Resume configuration differs; choose a new output directory')
    write(cp, config)
    # Identity preflight does not initialize models, open databases or call any API.
    index_counts = {}
    for kind in ['fixed', 'structured']:
        rows = read(args.indexes / kind / 'chunks.json')
        ids = [r['chunk_id'] for r in rows]
        if len(ids) != len(set(ids)):
            raise ValueError('Duplicate corpus ID')
        index_counts[kind] = len(ids)
    print(f"Selected {len(selected)} questions; {config['question_types']}; conditions={args.conditions}", flush=True)
    print(f"Maximum new outputs: {config['generative_api_calls_planned']}; output={output}", flush=True)
    write(output / 'preflight.json', {'input_hashes_valid': True, 'index_counts': index_counts, 'generative_api_calls': 0})
    if args.check_only:
        print('CHECK PASS. No model initialization or API call.', flush=True)
        return
    if not API_KEY and not args.prepare_only:
        raise RuntimeError('API key missing; no generation executed')
    indexes = {}
    model = None
    reranker = None
    if set(args.conditions) - {'B0'}:
        import torch
        torch.set_num_threads(4)
        from .run_baseline import LocalRetriever
        from app.embedding.embedding import get_embedding_model
        model = get_embedding_model()
        for condition, kind in [('B1', 'fixed'), ('R5', 'structured')]:
            if condition in args.conditions:
                indexes[kind] = LocalRetriever(args.indexes / kind)
        if 'R5' in args.conditions:
            from app.course_evaluation.reranker import CrossEncoderReranker
            reranker = CrossEncoderReranker()
    completed = 0
    stopped = False
    for m in selected:
        qid, query = m['question_id'], m['question']
        embedding = None
        for condition in args.conditions:
            target = output / 'items' / condition / (qid + '.json')
            if target.exists() and read(target).get('status') == 'completed':
                completed += 1
                continue
            cache = output / 'contexts' / condition / (qid + '.json')
            if cache.exists():
                context_record = read(cache)
            else:
                start = time.perf_counter()
                docs, pool = [], []
                if condition != 'B0':
                    if embedding is None:
                        embedding = model.encode(query, normalize_embeddings=True)
                    if condition == 'B1':
                        docs = indexes['fixed'].retrieve(query, 'faiss', 5, embedding)
                    else:
                        pool = indexes['structured'].retrieve(query, 'hybrid', 20, embedding, channel_k=30)
                        docs = reranker.rank(query, pool)[:5]
                context_record = {'question_id': qid, 'condition': condition, 'contexts': docs,
                                  'candidate_pool': pool, 'retrieval_latency_ms': (time.perf_counter() - start) * 1000}
                write(cache, context_record)
            if args.prepare_only:
                continue
            docs = context_record['contexts']
            content = '\n\n'.join(f"【资料{i}】\n来源：{d['metadata'].get('source', '')}\n{d['text']}" for i, d in enumerate(docs, 1)) or '未提供外部参考资料。'
            payload = {'model': LLM_MODEL, 'temperature': 0, 'seed': 42, 'max_tokens': 768, 'stream': False,
                       'messages': [{'role': 'user', 'content': PROMPT.format(context=content, question=query)}]}
            record = {'condition': condition, 'question_id': qid, 'question': query, 'question_type': m['question_type'],
                      'expected_behavior': m['expected_behavior'], 'reference_answer': m['answer'],
                      'gold_evidence': m['relevant_chunks'], 'request': payload, **context_record,
                      'review_status': 'not_scored', 'human_reviewed': False}
            start = time.perf_counter()
            try:
                request = urllib.request.Request(LLM_BASE_URL.rstrip('/') + '/chat/completions',
                    data=json.dumps(payload, ensure_ascii=False).encode('utf-8'),
                    headers={'Authorization': 'Bearer ' + API_KEY, 'Content-Type': 'application/json'})
                with urllib.request.urlopen(request, timeout=120) as response:
                    raw = json.load(response)
                answer = raw['choices'][0]['message']['content']
                if not answer:
                    raise ValueError('Empty answer')
                record.update(status='completed', answer=answer, raw_response=raw, usage=raw.get('usage', {}))
            except Exception as exc:
                record.update(status='failed', error_type=type(exc).__name__, http_status=getattr(exc, 'code', None))
                stopped = True
            record['generation_latency_ms'] = (time.perf_counter() - start) * 1000
            record['finished_at'] = time.strftime('%Y-%m-%d %H:%M:%S')
            write(target, record)
            if stopped:
                print('Stopped after API error; correct it and resume. No automatic retries.', flush=True)
                break
            completed += 1
            print(f"{completed}/{config['generative_api_calls_planned']} {condition} {qid}", flush=True)
        if stopped:
            break
    if not args.prepare_only:
        export_results(output, selected, args.conditions)
    unchanged = all(digest(args.indexes / name) == h for name, h in config['index_sha256'].items())
    write(output / 'status.json', {'completed': completed == config['generative_api_calls_planned'],
          'prepared_only': args.prepare_only, 'index_unchanged': unchanged, 'api_failure': stopped})
    if not unchanged:
        raise ValueError('Index snapshot changed')
    print('Output: ' + str(output), flush=True)


if __name__ == '__main__':
    main()
