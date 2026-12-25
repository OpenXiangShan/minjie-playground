"""Advisory checks of declared workload/sampling context; never select a method."""
import argparse
import json
from pathlib import Path
import sys

PROGRAM_TYPES = {
    'single_program_single_thread', 'multiprogram_single_thread',
    'single_program_multithread', 'mixed',
}
SAMPLING_METHODS = {'simpoint', 'looppoint', 'barrierpoint', 'co_phase', 'taskpoint'}


def check_sampling_compatibility(context):
    if not isinstance(context, dict):
        raise ValueError('sampling context must be a JSON object')
    messages = []

    def warn(code, message, *fields):
        messages.append({'severity': 'warning', 'code': code,
                         'message': message, 'fields': list(fields)})

    def object_field(name):
        value = context.get(name, {})
        if not isinstance(value, dict):
            warn('DECLARATION_INCONSISTENT', f'{name} 应为 object；相关属性暂按未确认处理。', name)
            return {}
        return value

    program = context.get('program_type')
    method = context.get('sampling_method')
    structure = context.get('parallel_structure', 'unknown')
    execution = object_field('execution')
    properties = object_field('properties')
    features = object_field('feature_policy')
    if not isinstance(program, str) or program not in PROGRAM_TYPES:
        warn('PROGRAM_TYPE_UNKNOWN', 'program_type 缺失或尚无对应规则，仍继续处理。', 'program_type')
    if not isinstance(method, str) or method not in SAMPLING_METHODS:
        warn('SAMPLING_METHOD_UNKNOWN', 'sampling_method 缺失或尚无对应规则，仍继续处理。', 'sampling_method')
    if program == 'single_program_single_thread':
        threads = execution.get('total_threads')
        if type(threads) is int and threads > 1:
            warn('DECLARATION_INCONSISTENT', '单程序单线程声明与 total_threads > 1 不一致。',
                 'program_type', 'execution.total_threads')
        if method in ('looppoint', 'barrierpoint', 'co_phase', 'taskpoint'):
            warn('METHOD_SPECIALIZATION_UNCONFIRMED',
                 '当前单线程声明下，应核对所选方法的适配目标、region 定义及必要条件。',
                 'program_type', 'sampling_method')
    if program == 'single_program_multithread' and method == 'simpoint':
        warn('SIMPOINT_MULTITHREAD_PROGRESS',
             '多线程使用 SimPoint：请验证最终 vector 与 region 能保留同步及线程进度影响；该组合不自动被判定为无效。',
             'program_type', 'sampling_method', 'feature_policy')
    if program == 'multiprogram_single_thread':
        if method == 'simpoint':
            warn('SIMPOINT_MULTIPROGRAM_INTERFERENCE',
                 '独立程序分别选点后合并运行时，请验证联合阶段和共享资源干扰是否有代表性。',
                 'program_type', 'sampling_method')
        if method in ('looppoint', 'barrierpoint', 'taskpoint'):
            warn('INDEPENDENT_PROGRAM_WORK_BOUNDARY_UNCONFIRMED',
                 '各程序独立执行：请确认所选 loop/barrier/task 边界如何定义整个系统的 region。',
                 'program_type', 'sampling_method')
    if method == 'barrierpoint' and properties.get('global_barriers') is not True:
        warn('GLOBAL_BARRIERS_NOT_CONFIRMED',
             'BarrierPoint 的全局 barrier 边界条件尚未确认，请核对实际程序结构和 region 生成证据。',
             'properties.global_barriers')
    if method == 'looppoint' and properties.get('stable_work_markers') is not True:
        warn('LOOP_WORK_MARKERS_NOT_CONFIRMED',
             'LoopPoint 的可重复 work marker 尚未确认，请检查边界稳定性与对应工作量。',
             'properties.stable_work_markers')
    dynamic = (structure == 'dynamic_tasks' or properties.get('dynamic_task_scheduling') is True)
    if dynamic and method in ('simpoint', 'looppoint', 'barrierpoint'):
        warn('DYNAMIC_SCHEDULE_REQUIRES_VALIDATION',
             '动态任务调度可能改变 region 内任务/线程分布，请验证调度变化下的代表性和 marker 可重现性。',
             'parallel_structure', 'properties.dynamic_task_scheduling')
    if program == 'single_program_multithread':
        identity = features.get('thread_identity', 'unknown')
        if identity == 'hart' and execution.get('fixed_thread_binding') is not True:
            warn('HART_THREAD_MAPPING_NOT_CONFIRMED',
                 '特征按 hart 组织但固定线程绑定未确认；线程迁移时 hart 不能直接视为同一程序线程。',
                 'feature_policy.thread_identity', 'execution.fixed_thread_binding')
        if identity in ('global', 'unknown'):
            warn('THREAD_FEATURE_ORGANIZATION_UNCONFIRMED',
                 '多线程特征的线程区分/聚合方式未确认，请检查最终 vector 是否保留方法需要的信息。',
                 'feature_policy.thread_identity')
    if program == 'mixed':
        warn('MIXED_WORKLOAD_REQUIRES_VALIDATION',
             '混合程序/线程结构需分别说明边界和覆盖口径，当前规则不能证明方法适用性。',
             'program_type', 'sampling_method')
    return {'schema_version': 1, 'rule_set': 'sampling-advisory-v1',
            'check_scope': 'declared_metadata_only', 'decision': 'continue',
            'warning_count': len(messages), 'warnings': messages}


def emit_compatibility_warnings(report):
    for item in report['warnings']:
        print(f"WARNING [{item['code']}] {item['message']}", file=sys.stderr)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--input', required=True, help='sampling input manifest or context JSON')
    parser.add_argument('--output', required=True, help='advisory report JSON')
    args = parser.parse_args()
    context = json.loads(Path(args.input).read_text(encoding='utf-8'))
    report = check_sampling_compatibility(context)
    emit_compatibility_warnings(report)
    Path(args.output).write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    # Suitability warnings must not become process failures, even under -W error.
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
