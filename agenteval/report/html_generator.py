"""
HTML Report Generator

Generates HTML evaluation reports with charts and drill-down details.
All difficulty-related styling and definitions are read from config/difficulty.py.
"""

from pathlib import Path
from typing import Union

from jinja2 import Environment
from markupsafe import Markup

from ..config.difficulty import (
    get_difficulty_color_map,
    get_difficulty_color_light_map,
    get_difficulty_css,
    get_difficulty_definitions,
    get_difficulty_order,
)
from ..models import EvaluationResult


HTML_TEMPLATE = """
<!DOCTYPE html>
<html lang="zh-CN">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>AgentEval Report - {{ agent_name }}</title>
    <script src="https://cdn.jsdelivr.net/npm/chart.js"></script>
    <script>
        /* ===== Color palette for auto-assignment (dimensions) ===== */
        const PALETTE_SOLID = [
            'rgba(102,126,234,0.8)',
            'rgba(72,187,120,0.8)',
            'rgba(237,137,54,0.8)',
            'rgba(245,101,101,0.8)',
            'rgba(56,178,172,0.8)',
            'rgba(159,122,234,0.8)',
        ];
        const PALETTE_LIGHT = [
            'rgba(102,126,234,0.35)',
            'rgba(72,187,120,0.35)',
            'rgba(237,137,54,0.35)',
            'rgba(245,101,101,0.35)',
            'rgba(56,178,172,0.35)',
            'rgba(159,122,234,0.35)',
        ];

        /**
         * Create a dual-bar chart (Avg Score + Pass Rate).
         * @param {string}      canvasId   - DOM element id of <canvas>
         * @param {string[]}    labels     - X-axis labels
         * @param {number[]}    scores     - Avg Score values (0-1)
         * @param {number[]}    passRates  - Pass Rate values (0-1)
         * @param {Object|null} solidHint  - label → solid color map (null = auto palette)
         * @param {Object|null} lightHint  - label → light color map (null = auto palette)
         */
        function createStatChart(canvasId, labels, scores, passRates, solidHint, lightHint) {
            const el = document.getElementById(canvasId);
            if (!el || labels.length === 0) return;

            const solidColors = labels.map((l, i) =>
                (solidHint && solidHint[l]) ? solidHint[l] : PALETTE_SOLID[i % PALETTE_SOLID.length]
            );
            const lightColors = labels.map((l, i) =>
                (lightHint && lightHint[l]) ? lightHint[l] : PALETTE_LIGHT[i % PALETTE_LIGHT.length]
            );

            new Chart(el.getContext('2d'), {
                type: 'bar',
                data: {
                    labels: labels,
                    datasets: [
                        {
                            label: 'Avg Score',
                            data: scores,
                            backgroundColor: solidColors,
                            borderRadius: 4,
                        },
                        {
                            label: 'Pass Rate',
                            data: passRates,
                            backgroundColor: lightColors,
                            borderRadius: 4,
                        }
                    ]
                },
                options: {
                    responsive: true,
                    scales: { y: { beginAtZero: true, max: 1.0, ticks: { stepSize: 0.2 } } },
                    plugins: { legend: { display: true, position: 'bottom' } }
                }
            });
        }
    </script>
    <style>
        * { margin: 0; padding: 0; box-sizing: border-box; }

        body {
            font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif;
            background: #f0f2f5;
            color: #333;
            line-height: 1.6;
        }

        .container { max-width: 1200px; margin: 0 auto; padding: 20px; }

        /* ===== Header ===== */
        header {
            background: linear-gradient(135deg, #667eea 0%, #764ba2 100%);
            color: white;
            padding: 40px;
            border-radius: 12px;
            margin-bottom: 24px;
            display: flex;
            justify-content: space-between;
            align-items: center;
            flex-wrap: wrap;
            gap: 20px;
        }

        .header-left h1 { font-size: 2em; margin-bottom: 8px; }
        .header-left .meta { opacity: 0.9; font-size: 0.9em; }

        .overall-score {
            text-align: center;
            background: rgba(255,255,255,0.15);
            border-radius: 12px;
            padding: 20px 32px;
        }
        .overall-score .score-value { font-size: 3.5em; font-weight: 800; }
        .overall-score .score-label { font-size: 0.85em; opacity: 0.9; }

        /* ===== Summary Cards ===== */
        .summary-cards {
            display: grid;
            grid-template-columns: repeat(auto-fit, minmax(180px, 1fr));
            gap: 16px;
            margin-bottom: 24px;
        }

        .card {
            background: white;
            padding: 20px;
            border-radius: 10px;
            box-shadow: 0 1px 3px rgba(0,0,0,0.08);
            text-align: center;
        }

        .card h3 { color: #667eea; font-size: 0.8em; text-transform: uppercase; margin-bottom: 8px; }
        .card .value { font-size: 2.2em; font-weight: 700; }
        .card .sub { font-size: 0.8em; color: #888; margin-top: 4px; }

        /* ===== Chart Sections ===== */
        .chart-section {
            display: grid;
            grid-template-columns: 1fr 1fr;
            gap: 24px;
            margin-bottom: 24px;
            align-items: stretch;
        }

        .chart-section-full {
            margin-bottom: 24px;
        }

        @media (max-width: 768px) {
            .chart-section { grid-template-columns: 1fr; }
        }

        .panel {
            background: white;
            padding: 24px;
            border-radius: 10px;
            box-shadow: 0 1px 3px rgba(0,0,0,0.08);
        }

        .panel h2 {
            margin-bottom: 16px;
            font-size: 1.2em;
            color: #333;
            display: flex;
            align-items: center;
            gap: 8px;
        }

        .dim-list { list-style: none; }
        .dim-item {
            padding: 12px 16px;
            border-bottom: 1px solid #f0f0f0;
            display: flex;
            justify-content: space-between;
            align-items: center;
        }
        .dim-item:last-child { border-bottom: none; }
        .dim-name { font-weight: 600; }
        .dim-stats { font-size: 0.8em; color: #888; margin-top: 2px; }

        .score-badge {
            padding: 6px 14px;
            border-radius: 16px;
            font-weight: 700;
            color: white;
            font-size: 0.95em;
        }

        .score-high { background: #48bb78; }
        .score-medium { background: #ed8936; }
        .score-low { background: #f56565; }

        /* ===== Difficulty Badges (from config) ===== */
        .difficulty-badge {
            padding: 2px 8px;
            border-radius: 8px;
            font-size: 0.75em;
            font-weight: 600;
            text-transform: uppercase;
        }
{{ difficulty_css }}

        /* ===== Tooltip ===== */
        .tooltip-trigger {
            display: inline-flex;
            align-items: center;
            justify-content: center;
            width: 18px;
            height: 18px;
            border-radius: 50%;
            background: #e2e8f0;
            color: #4a5568;
            font-size: 0.7em;
            font-weight: 700;
            cursor: help;
            position: relative;
        }
        .tooltip-trigger .tooltip-content {
            display: none;
            position: absolute;
            top: 24px;
            left: 50%;
            transform: translateX(-50%);
            background: #2d3748;
            color: white;
            padding: 12px 16px;
            border-radius: 8px;
            font-size: 12px;
            font-weight: 400;
            line-height: 1.6;
            white-space: nowrap;
            z-index: 100;
            box-shadow: 0 4px 12px rgba(0,0,0,0.2);
        }
        .tooltip-trigger:hover .tooltip-content { display: block; }

        /* ===== Filter Bar ===== */
        .filter-bar {
            display: flex;
            gap: 12px;
            margin-bottom: 16px;
            align-items: center;
            flex-wrap: wrap;
        }
        .filter-bar label { font-size: 0.85em; font-weight: 600; color: #555; }
        .filter-bar select {
            padding: 6px 12px;
            border: 1px solid #d0d5dd;
            border-radius: 6px;
            font-size: 0.85em;
            background: white;
            color: #333;
        }

        /* ===== Case Details ===== */
        .cases-section {
            background: white;
            padding: 24px;
            border-radius: 10px;
            box-shadow: 0 1px 3px rgba(0,0,0,0.08);
            margin-bottom: 24px;
        }

        .cases-section > h2 { margin-bottom: 16px; font-size: 1.2em; }

        .dim-group { margin-bottom: 16px; }

        .dim-group-header {
            cursor: pointer;
            padding: 12px 16px;
            background: #f7f8fc;
            border-radius: 8px;
            font-weight: 600;
            display: flex;
            justify-content: space-between;
            align-items: center;
            user-select: none;
        }

        .dim-group-header:hover { background: #eef0f8; }

        .dim-group-header .arrow {
            transition: transform 0.2s;
            font-size: 0.8em;
        }

        details[open] .dim-group-header .arrow { transform: rotate(90deg); }

        .case-list { padding: 8px 0; }

        .case-row {
            padding: 10px 16px;
            border-bottom: 1px solid #f5f5f5;
            display: grid;
            grid-template-columns: 100px 1fr 100px 80px 80px;
            align-items: center;
            gap: 12px;
            font-size: 0.9em;
        }

        .case-row:last-child { border-bottom: none; }

        .case-id { font-family: monospace; color: #667eea; font-weight: 600; }

        .status-badge {
            padding: 3px 10px;
            border-radius: 10px;
            font-size: 0.8em;
            font-weight: 600;
            text-align: center;
        }

        .status-scored { background: #c6f6d5; color: #22543d; }
        .status-error { background: #fed7d7; color: #742a2a; }
        .status-na { background: #e2e8f0; color: #4a5568; }

        /* Case detail expandable */
        .case-detail {
            padding: 12px 16px 12px 116px;
            background: #fafbfd;
            border-bottom: 1px solid #f0f0f0;
            font-size: 0.85em;
        }

        .case-detail .feedback {
            margin-bottom: 10px;
            color: #555;
            line-height: 1.5;
        }

        .case-detail .feedback strong { color: #333; }

        .dim-score-row {
            display: grid;
            grid-template-columns: 160px 60px 60px 1fr;
            gap: 8px;
            padding: 4px 0;
            align-items: start;
        }

        .dim-score-row .dim-label { font-weight: 600; color: #555; }
        .dim-score-row .dim-val { font-weight: 700; }
        .dim-score-row .dim-weight { color: #999; }
        .dim-score-row .dim-reason { color: #777; }

        /* ===== Error Section ===== */
        .error-section {
            background: #fff5f5;
            border: 1px solid #feb2b2;
            padding: 20px;
            border-radius: 10px;
            margin-bottom: 24px;
        }

        .error-section h2 { color: #c53030; margin-bottom: 12px; }
        .error-section ul { padding-left: 20px; }
        .error-section li { margin-bottom: 4px; }

        /* ===== Footer ===== */
        footer { text-align: center; padding: 20px; color: #999; font-size: 0.85em; }
    </style>
</head>
<body>

{# ===== Reusable stat panel macro ===== #}
{% macro stat_panel(title, chart_id, items, solid_hint, light_hint, tooltip_html="") %}
<div class="chart-section">
    <div class="panel">
        <h2>
            {{ title }}
            {% if tooltip_html %}
            <span class="tooltip-trigger">?
                <span class="tooltip-content">{{ tooltip_html }}</span>
            </span>
            {% endif %}
        </h2>
        <canvas id="{{ chart_id }}"></canvas>
    </div>
    <div class="panel">
        <h2>{{ title }} Details</h2>
        <ul class="dim-list">
            {% for item in items %}
            <li class="dim-item">
                <div>
                    <div class="dim-name">{{ item.badge_html }}</div>
                    <div class="dim-stats">
                        {{ item.total }} cases |
                        {{ item.scored }} scored |
                        pass {{ "%.0f"|format(item.pass_rate * 100) }}%
                    </div>
                </div>
                <span class="score-badge score-{{ 'high' if item.score >= 0.7 else 'medium' if item.score >= 0.4 else 'low' }}">
                    {{ "%.2f"|format(item.score) }}
                </span>
            </li>
            {% endfor %}
        </ul>
    </div>
</div>
<script>
(function() {
    createStatChart(
        '{{ chart_id }}',
        {{ items | map(attribute='label') | list | tojson }},
        {{ items | map(attribute='score') | list | tojson }},
        {{ items | map(attribute='pass_rate') | list | tojson }},
        {{ solid_hint | tojson }},
        {{ light_hint | tojson }}
    );
})();
</script>
{% endmacro %}

    <div class="container">

        <!-- Header with Overall Score -->
        <header>
            <div class="header-left">
                <h1>AgentEval Report</h1>
                <div class="meta">
                    <p><strong>Agent:</strong> {{ agent_name }} ({{ version_tag }})</p>
                    <p><strong>Model:</strong> {{ model }}</p>
                    <p><strong>Parser:</strong> {{ parser }}</p>
                    <p><strong>Run Time:</strong> {{ run_at }}</p>
                </div>
            </div>
            <div class="overall-score">
                <div class="score-value">{{ "%.2f"|format(overall_score) }}</div>
                <div class="score-label">Overall Score (median)</div>
            </div>
        </header>

        <!-- Summary Cards -->
        <div class="summary-cards">
            <div class="card">
                <h3>Total Cases</h3>
                <div class="value">{{ summary.total_cases }}</div>
            </div>
            <div class="card">
                <h3>Scored</h3>
                <div class="value">{{ summary.scored_cases }}</div>
            </div>
            <div class="card">
                <h3>Pass Rate</h3>
                <div class="value">{{ "%.0f"|format(summary.pass_rate * 100) }}%</div>
                <div class="sub">median >= 0.6</div>
            </div>
            <div class="card">
                <h3>Errors</h3>
                <div class="value">{{ summary.error_cases }}</div>
            </div>
        </div>

        <!-- Score by Difficulty -->
        {% set diff_tooltip %}{% for dd in difficulty_definitions %}{{ dd.id }}: {{ dd.description }}<br>{% endfor %}{% endset %}
        {{ stat_panel("Score by Difficulty", "difficultyChart", difficulty_items, difficulty_color_map, difficulty_color_light_map, diff_tooltip) }}

        <!-- Score by Dimension -->
        {{ stat_panel("Score by Dimension", "dimensionChart", dimension_items, none, none) }}

        <!-- Dimension x Difficulty Cross Chart -->
        {% if dim_diff_data %}
        <div class="chart-section-full">
            <div class="panel">
                <h2>
                    Dimension x Difficulty
                    <span class="tooltip-trigger">?
                        <span class="tooltip-content">
                            Each dimension broken down by difficulty level.
                        </span>
                    </span>
                </h2>
                <canvas id="dimDiffChart"></canvas>
            </div>
        </div>
        {% endif %}

        <!-- Case Details with Filter -->
        {% if cases_by_dimension %}
        <div class="cases-section">
            <h2>Case Details</h2>
            <div class="filter-bar">
                <label>Dimension:</label>
                <select id="filterDimension" onchange="filterCases()">
                    <option value="all">All</option>
                    {% for dim in cases_by_dimension.keys() %}
                    <option value="{{ dim }}">{{ dim }}</option>
                    {% endfor %}
                </select>
                <label>Difficulty:</label>
                <select id="filterDifficulty" onchange="filterCases()">
                    <option value="all">All</option>
                    {% for dd in difficulty_definitions %}
                    <option value="{{ dd.id }}">{{ dd.id }}</option>
                    {% endfor %}
                    <option value="unspecified">unspecified</option>
                </select>
            </div>
            {% for dim, cases in cases_by_dimension.items() %}
            <details class="dim-group" data-dimension="{{ dim }}" open>
                <summary class="dim-group-header">
                    <span>
                        {{ dim }}
                        ({{ cases | selectattr('status', 'equalto', 'scored') | list | length }} scored,
                         {{ cases | selectattr('status', 'equalto', 'error') | list | length }} errors)
                    </span>
                    <span class="arrow">&#9654;</span>
                </summary>
                <div class="case-list">
                    {% for case in cases %}
                    <div class="case-row" data-dimension="{{ dim }}" data-difficulty="{{ case.difficulty or 'unspecified' }}">
                        <span class="case-id">{{ case.id }}</span>
                        <span>{{ case.name }}</span>
                        <span>
                            {% if case.difficulty %}
                            <span class="difficulty-badge diff-{{ case.difficulty }}">{{ case.difficulty }}</span>
                            {% else %}
                            <span class="difficulty-badge diff-unspecified">-</span>
                            {% endif %}
                        </span>
                        <span class="status-badge status-{{ case.status }}">{{ case.status }}</span>
                        <span>
                            {% if case.median_score is not none %}
                            {{ "%.2f"|format(case.median_score) }}
                            {% else %}
                            -
                            {% endif %}
                        </span>
                    </div>
                    {% if case.model_results %}
                    {% for mr in case.model_results if mr.fail_reason is none %}
                    <div class="case-detail" data-dimension="{{ dim }}" data-difficulty="{{ case.difficulty or 'unspecified' }}">
                        <div class="feedback">
                            <strong>{{ mr.model }}:</strong> {{ mr.feedback }}
                        </div>
                        {% if mr.dimensions %}
                        {% for d in mr.dimensions %}
                        <div class="dim-score-row">
                            <span class="dim-label">{{ d.name }}</span>
                            <span class="dim-val score-badge score-{{ 'high' if d.score >= 0.7 else 'medium' if d.score >= 0.4 else 'low' }}" style="padding: 2px 8px; font-size: 0.85em;">
                                {{ "%.1f"|format(d.score) }}
                            </span>
                            <span class="dim-weight">w:{{ d.weight }}%</span>
                            <span class="dim-reason">{{ d.reason }}</span>
                        </div>
                        {% endfor %}
                        {% endif %}
                    </div>
                    {% endfor %}
                    {% endif %}
                    {% if case.status == 'error' %}
                    <div class="case-detail" data-dimension="{{ dim }}" data-difficulty="{{ case.difficulty or 'unspecified' }}">
                        <div class="feedback" style="color: #c53030;">
                            <strong>Error ({{ case.error_type }}):</strong> {{ case.error_detail }}
                        </div>
                    </div>
                    {% endif %}
                    {% endfor %}
                </div>
            </details>
            {% endfor %}
        </div>
        {% endif %}

        <!-- Errors Summary -->
        {% if errors_summary %}
        <div class="error-section">
            <h2>Error Summary</h2>
            <ul>
                {% for error_type, count in errors_summary.items() %}
                <li><strong>{{ error_type }}:</strong> {{ count }}</li>
                {% endfor %}
            </ul>
        </div>
        {% endif %}

        <footer>Generated by AgentEval</footer>
    </div>

    <script>
        /* ===== Dimension x Difficulty (grouped bar chart) ===== */
        {% if dim_diff_data %}
        (function() {
            const diffColorMap = {{ difficulty_color_map | tojson }};
            const el = document.getElementById('dimDiffChart');
            if (!el) return;
            const data = {{ dim_diff_data | tojson }};
            const dims = data.dimensions;
            const diffLevels = data.difficulty_levels;

            const datasets = diffLevels.map(d => ({
                label: d,
                data: dims.map(dim => {
                    const val = data.scores[dim];
                    return val ? (val[d] || 0) : 0;
                }),
                backgroundColor: diffColorMap[d] || diffColorMap['unspecified'],
                borderRadius: 4,
            }));

            new Chart(el.getContext('2d'), {
                type: 'bar',
                data: { labels: dims, datasets: datasets },
                options: {
                    responsive: true,
                    scales: { y: { beginAtZero: true, max: 1.0, ticks: { stepSize: 0.2 } } },
                    plugins: { legend: { display: true, position: 'bottom' } }
                }
            });
        })();
        {% endif %}

        /* ===== Filter logic ===== */
        function filterCases() {
            const dimFilter = document.getElementById('filterDimension').value;
            const diffFilter = document.getElementById('filterDifficulty').value;

            document.querySelectorAll('.dim-group').forEach(group => {
                const groupDim = group.dataset.dimension;
                if (dimFilter !== 'all' && groupDim !== dimFilter) {
                    group.style.display = 'none';
                    return;
                }
                group.style.display = '';

                let hasVisible = false;
                group.querySelectorAll('.case-row, .case-detail').forEach(el => {
                    const elDiff = el.dataset.difficulty;
                    if (diffFilter !== 'all' && elDiff !== diffFilter) {
                        el.style.display = 'none';
                    } else {
                        el.style.display = '';
                        if (el.classList.contains('case-row')) hasVisible = true;
                    }
                });

                if (diffFilter !== 'all' && !hasVisible) {
                    group.style.display = 'none';
                }
            });
        }
    </script>
</body>
</html>
"""


class HTMLReportGenerator:
    """HTML report generator."""

    def generate(self, result: EvaluationResult, output_path: Union[str, Path]):
        """
        Generate an HTML report.

        Args:
            result: Evaluation result
            output_path: Output file path
        """
        output_path = Path(output_path)
        output_path.parent.mkdir(parents=True, exist_ok=True)

        difficulty_order = get_difficulty_order()
        by_difficulty = result.summary.by_difficulty or {}
        by_dim = result.summary.by_dimension or {}

        # Build difficulty_items for stat_panel macro
        sorted_difficulties = [d for d in difficulty_order if d in by_difficulty]
        difficulty_items = []
        for diff in sorted_difficulties:
            stats = by_difficulty[diff]
            difficulty_items.append({
                "label": diff,
                "badge_html": Markup(f'<span class="difficulty-badge diff-{diff}">{diff}</span>'),
                "total": stats.get("total", 0),
                "scored": stats.get("scored", 0),
                "pass_rate": stats.get("pass_rate", 0.0),
                "score": stats.get("avg_score", 0.0),
            })

        # Build dimension_items for stat_panel macro
        dimension_items = []
        for dim, dim_summary in by_dim.items():
            ds = result.dimension_scores.get(dim)
            scored = dim_summary.get("scored", 0)
            total = dim_summary.get("total", 0)
            dim_cases = result.cases_by_dimension.get(dim, [])
            passed = sum(
                1 for c in dim_cases
                if c.status == "scored" and c.median_score is not None and c.median_score >= 0.6
            )
            pass_rate = passed / scored if scored > 0 else 0.0
            dimension_items.append({
                "label": dim,
                "badge_html": dim,
                "total": total,
                "scored": scored,
                "pass_rate": pass_rate,
                "score": ds.score if ds else 0.0,
            })

        # Dimension x Difficulty cross data
        by_dim_diff = result.summary.by_dimension_difficulty or {}
        dim_diff_data = None
        if by_dim_diff:
            all_diffs = set()
            for dim_data in by_dim_diff.values():
                all_diffs.update(dim_data.keys())
            sorted_diffs = [d for d in difficulty_order if d in all_diffs]

            scores_map = {}
            for dim, diff_data in by_dim_diff.items():
                scores_map[dim] = {
                    diff: diff_data[diff].get("avg_score", 0)
                    if isinstance(diff_data.get(diff), dict)
                    else 0
                    for diff in sorted_diffs
                }

            dim_diff_data = {
                "dimensions": list(by_dim_diff.keys()),
                "difficulty_levels": sorted_diffs,
                "scores": scores_map,
            }

        env = Environment(autoescape=True)
        template = env.from_string(HTML_TEMPLATE)
        html_content = template.render(
            agent_name=result.agent_name,
            version_tag=result.version_tag,
            model=result.model,
            run_at=(
                result.run_at.strftime("%Y-%m-%d %H:%M:%S") if result.run_at else ""
            ),
            parser=result.parser,
            overall_score=result.overall_score,
            summary=result.summary,
            dimension_scores=result.dimension_scores,
            cases_by_dimension=result.cases_by_dimension,
            errors_summary=result.errors_summary,
            # Stat panel items
            difficulty_items=difficulty_items,
            dimension_items=dimension_items,
            # Difficulty config
            difficulty_definitions=get_difficulty_definitions(),
            difficulty_css=Markup(get_difficulty_css()),
            difficulty_color_map=get_difficulty_color_map(),
            difficulty_color_light_map=get_difficulty_color_light_map(),
            # Dimension x Difficulty cross data
            dim_diff_data=dim_diff_data,
        )

        with open(output_path, "w", encoding="utf-8") as f:
            f.write(html_content)
