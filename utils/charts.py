import json
import datetime
from bisect import bisect_left
from html import escape


# Fixed thresholds keep the same color meaningful as the activity history grows.
_HEATMAP_LEVELS = (
    (0, "rgba(148, 163, 184, 0.32)"),
    (10, "#b7ebc9"),
    (100, "#72d895"),
    (500, "#36b874"),
    (2000, "#15925a"),
    (10000, "#0a6b43"),
    (None, "#06452e"),
)


def generate_heatmap_html(daily_activity, *, legacy_activity_days=(), legacy_activity_sources=None):
    today = datetime.date.today()
    legacy_activity_days = set(legacy_activity_days)
    # 从 2026-01-01 开始计算
    start_date = datetime.date(2026, 1, 1)
    
    # 如果今天还没到2026年，或者就是为了展示全年的效果，可以固定到今天，但为了遵循“从2026年1月1日开始”
    # 我们可以计算到今年年底，或者就是计算到今天（但起点是2026-01-01）
    if today < start_date:
        today = datetime.date(2026, 12, 31) # 如果系统时间不对，默认展示2026一整年
        
    start_sunday = start_date - datetime.timedelta(days=(start_date.weekday() + 1) % 7)
    
    weeks = []
    current_date = start_sunday
    while current_date <= today:
        week = []
        for _ in range(7):
            if current_date < start_date or current_date > today:
                week.append(None)
            else:
                week.append(current_date)
            current_date += datetime.timedelta(days=1)
        weeks.append(week)
        
    months_html = '<div style="display: flex; font-size: 14px; color: #8b949e; height: 20px; align-items: flex-end; padding-bottom: 4px;">'
    current_month = None
    for week in weeks:
        day = next((d for d in week if d is not None), None)
        if day and day.month != current_month:
            months_html += f'<div style="width: 18px; overflow: visible; white-space: nowrap; color: #8b949e;">{day.strftime("%b")}</div>'
            current_month = day.month
        else:
            months_html += f'<div style="width: 18px;"></div>'
    months_html += '</div>'
    
    cutoffs = [maximum for maximum, _ in _HEATMAP_LEVELS if maximum is not None]
    level_styles = []
    legend_cells = []
    for level, (maximum, color) in enumerate(_HEATMAP_LEVELS):
        level_styles.append(f'.heatmap-container [data-level="{level}"] {{ background-color: {color}; }}')
        if level == 0:
            label = "无记录"
        else:
            minimum = cutoffs[level - 1] + 1
            label = f"{minimum:,}–{maximum:,} 次" if maximum is not None else f"{minimum:,} 次及以上"
        legend_cells.append(
            f'<div class="legend-cell" data-level="{level}" title="{label}" role="img" aria-label="{label}"></div>'
        )

    grid_html = '<div class="heatmap-grid">'
    for week in weeks:
        grid_html += '<div class="heatmap-col">'
        for day in week:
            if day is None:
                grid_html += '<div class="heatmap-cell hidden"></div>'
            else:
                date_str = day.isoformat()
                count = daily_activity.get(date_str, 0)
                level = bisect_left(cutoffs, count)
                
                if count > 0:
                    title = f"{date_str} 录入/修改了 {count} 次题目"
                    sources = (legacy_activity_sources or {}).get(date_str)
                    if sources:
                        detail = "、".join(f"{source} {n} 条" for source, n in sources.items())
                        title = f"{date_str} 历史记录 {count} 条（{detail}）"
                    elif date_str in legacy_activity_days:
                        title += "（旧录题日志）"
                else:
                    title = f"{date_str} 无记录"
                grid_html += f'<div class="heatmap-cell" data-level="{level}" title="{escape(title)}"></div>'
        grid_html += '</div>'
    grid_html += '</div>'
    
    html = f"""
    <style>
    .heatmap-container {{
        display: flex;
        flex-direction: column;
        font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Helvetica, Arial, sans-serif;
        background:
            radial-gradient(circle at 92% 8%, rgba(124, 58, 237, 0.10), transparent 12rem),
            linear-gradient(180deg, rgba(249, 250, 255, 0.96) 0%, rgba(235, 241, 251, 0.94) 100%);
        color: #263241;
        padding: 20px;
        border-radius: 12px;
        border: 1px solid rgba(96, 125, 170, 0.18);
        box-shadow: 0 14px 34px rgba(31, 35, 48, 0.08);
        width: 100%;
        height: 300px;
        box-sizing: border-box;
        overflow: hidden;
        margin-bottom: 0px;
    }}
    @keyframes chartFadeUp {{
        from {{ opacity: 0; transform: translateY(8px); }}
        to {{ opacity: 1; transform: translateY(0); }}
    }}
    .heatmap-scroll-area {{
        display: flex;
        align-items: center;
        flex: 1;
        min-width: 0;
        overflow-x: auto;
        overflow-y: hidden;
        padding-top: 18px;
        padding-bottom: 5px;
        scroll-behavior: auto;
        overscroll-behavior-x: contain;
        scrollbar-width: none;
    }}
    .heatmap-scroll-area::-webkit-scrollbar {{
        display: none;
    }}
    .heatmap-position {{
        appearance: none;
        width: 100%;
        height: 12px;
        flex: 0 0 12px;
        margin: 0;
        background: rgba(148, 163, 184, 0.16);
        border-radius: 4px;
        cursor: ew-resize;
    }}
    .heatmap-position[hidden] {{ display: none; }}
    .heatmap-position::-webkit-slider-thumb {{
        appearance: none;
        width: var(--thumb-width, 32px);
        height: 12px;
        background: rgba(100, 116, 139, 0.46);
        border-radius: 4px;
    }}
    .heatmap-position::-moz-range-thumb {{
        width: var(--thumb-width, 32px);
        height: 12px;
        border: 0;
        background: rgba(100, 116, 139, 0.46);
        border-radius: 4px;
    }}
    .heatmap-position::-webkit-slider-thumb:hover {{
        background: rgba(71, 85, 105, 0.62);
    }}
    .heatmap-content {{ flex: 0 0 auto; width: max-content; }}
    .heatmap-grid {{
        display: flex;
        gap: 4px;
    }}
    .heatmap-col {{
        display: flex;
        flex-direction: column;
        gap: 4px;
    }}
    .heatmap-cell {{
        width: 14px;
        height: 14px;
        border-radius: 3px;
        position: relative;
    }}
    .heatmap-cell:not(.hidden):hover {{
        outline: 1px solid #64748b;
        outline-offset: 1px;
    }}
    {''.join(level_styles)}
    .heatmap-cell.hidden {{ background-color: transparent; pointer-events: none; }}
    
    .heatmap-footer {{
        display: flex;
        justify-content: flex-end;
        width: 100%;
        margin-top: 10px;
        font-size: 14px;
        color: #64748b;
        align-items: center;
    }}
    .legend {{
        display: flex;
        align-items: center;
        gap: 4px;
    }}
    .legend-cell {{
        width: 14px;
        height: 14px;
        border-radius: 3px;
    }}
    </style>
    <div class="heatmap-container">
        <div class="heatmap-scroll-area" tabindex="0" role="region" aria-label="活跃日期，左右滚动查看历史">
            <div style="display: flex; flex-direction: column; gap: 4px; font-size: 14px; color: #64748b; margin-right: 8px; margin-top: 20px; position: sticky; left: 0; background-color: transparent; z-index: 2;">
                <div style="height: 14px;"></div>
                <div style="height: 14px; line-height: 14px;">M</div>
                <div style="height: 14px;"></div>
                <div style="height: 14px; line-height: 14px;">W</div>
                <div style="height: 14px;"></div>
                <div style="height: 14px; line-height: 14px;">F</div>
                <div style="height: 14px;"></div>
            </div>
            <div class="heatmap-content">
                {months_html}
                {grid_html}
            </div>
        </div>
        <input class="heatmap-position" type="range" min="0" max="1" value="1"
            step="1" aria-label="左右查看活跃题目历史" hidden>
        <div class="heatmap-footer">
            <div class="legend">
                Less
                {''.join(legend_cells)}
                More
            </div>
        </div>
    </div>
    """
    # Drive scrolling with a local range control rather than an iframe's
    # native scrollbar. This also keeps drag events out of Streamlit.
    return '''<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">
    <style>html,body{margin:0;padding:0;background:transparent}</style></head><body>''' + html + '''
    <script>
    (()=>{
        const area=document.querySelector('.heatmap-scroll-area');
        const slider=document.querySelector('.heatmap-position');
        let followLatest=true,pending=false;
        const sync=()=>{slider.value=String(Math.round(area.scrollLeft));};
        const resize=()=>{
            pending=false;
            const width=area.clientWidth,total=area.scrollWidth;
            if(!width)return;
            const max=Math.max(0,total-width);
            slider.hidden=!max;
            slider.disabled=!max;
            slider.max=String(max);
            slider.style.setProperty('--thumb-width',Math.max(24,width*width/total)+'px');
            if(followLatest)area.scrollLeft=max;
            sync();
        };
        const schedule=()=>{if(!pending){pending=true;requestAnimationFrame(resize);}};
        for(const event of ['wheel','keydown','touchstart'])
            area.addEventListener(event,()=>{followLatest=false;},{passive:true});
        slider.addEventListener('pointerdown',()=>{followLatest=false;});
        slider.addEventListener('input',()=>{
            followLatest=false;
            area.scrollLeft=slider.valueAsNumber;
        });
        area.addEventListener('scroll',sync,{passive:true});
        new ResizeObserver(schedule).observe(area);
        document.fonts?.ready.then(schedule);schedule();
    })();
    </script></body></html>'''

def _generate_activity_curve_html_legacy(hourly_activity_by_day):
    today = datetime.date.today()
    days_data = []
    for i in range(7):
        d = today - datetime.timedelta(days=i)
        date_str = d.isoformat()
        if i == 0:
            label = "今天"
        elif i == 1:
            label = "昨天"
        else:
            label = d.strftime("%m-%d")
            
        hourly_counts = [hourly_activity_by_day.get(date_str, {}).get(str(h).zfill(2), 0) for h in range(24)]
        days_data.append({
            "label": label,
            "date": date_str,
            "counts": hourly_counts
        })
        
    days_data_json = json.dumps(days_data)
    
    html = f"""
    <style>
        @keyframes activityFadeUp {{
            from {{ opacity: 0; transform: translateY(8px); }}
            to {{ opacity: 1; transform: translateY(0); }}
        }}
        .activity-card {{
            position: relative;
            width: 100%;
            height: 260px;
            background:
                radial-gradient(circle at 88% 10%, rgba(0, 122, 255, 0.18), transparent 12rem),
                linear-gradient(180deg, #111722 0%, #0d1117 100%);
            border-radius: 12px;
            border: 1px solid rgba(255, 255, 255, 0.08);
            padding: 10px;
            box-sizing: border-box;
            box-shadow: 0 14px 34px rgba(15, 23, 42, 0.16);
            transition: transform 0.16s ease, box-shadow 0.16s ease, border-color 0.16s ease;
            animation: activityFadeUp 0.4s ease both;
        }}
        .activity-card:hover {{
            transform: translateY(-2px);
            border-color: rgba(96, 165, 250, 0.34);
            box-shadow: 0 18px 44px rgba(15, 23, 42, 0.22);
        }}
        .activity-header {{
            position: absolute;
            top: 10px;
            left: 20px;
            right: 18px;
            z-index: 10;
            display: flex;
            align-items: center;
            gap: 14px;
            min-width: 0;
        }}
        .activity-title {{
            flex: 0 0 auto;
            color: #c9d1d9;
            font-size: 16px;
            font-weight: 700;
            white-space: nowrap;
        }}
        .day-selector-shell {{
            position: relative;
            flex: 1 1 auto;
            min-width: 160px;
            max-width: 460px;
            overflow-x: auto;
            overflow-y: hidden;
            background-color: rgba(255,255,255,0.055);
            padding: 3px;
            border-radius: 8px;
            scrollbar-width: thin;
            scrollbar-color: rgba(148, 163, 184, 0.45) transparent;
        }}
        .day-selector-shell::-webkit-scrollbar {{
            height: 5px;
        }}
        .day-selector-shell::-webkit-scrollbar-track {{
            background: transparent;
        }}
        .day-selector-shell::-webkit-scrollbar-thumb {{
            background: rgba(148, 163, 184, 0.45);
            border-radius: 999px;
        }}
        #day-selector {{
            position: relative;
            display: flex;
            gap: 6px;
            width: max-content;
            min-width: 100%;
        }}
        .day-selector-indicator {{
            position: absolute;
            top: 0;
            left: 0;
            height: 100%;
            width: 0;
            border-radius: 6px;
            background: linear-gradient(180deg, #2f3745 0%, #202733 100%);
            box-shadow: 0 6px 16px rgba(0,0,0,0.22), inset 0 1px 0 rgba(255,255,255,0.08);
            transform: translateX(0);
            transition: transform 0.24s cubic-bezier(.2,.8,.2,1), width 0.24s cubic-bezier(.2,.8,.2,1);
            z-index: 0;
            pointer-events: none;
        }}
        .day-selector-btn {{
            position: relative;
            z-index: 1;
            flex: 0 0 auto;
            padding: 3px 10px;
            min-width: 48px;
            border-radius: 6px;
            color: #8b949e;
            font-size: 12px;
            line-height: 18px;
            text-align: center;
            cursor: pointer;
            user-select: none;
            transition: color 0.18s ease, transform 0.18s ease;
        }}
        .day-selector-btn:hover {{
            color: #dbeafe;
        }}
        .day-selector-btn.active {{
            color: #ffffff;
            transform: translateY(-1px);
        }}
        #activity-chart {{
            width: 100%;
            height: 100%;
            transition: opacity 0.22s ease, transform 0.22s ease;
        }}
    </style>
    <div class="activity-card">
        <!-- 自定义图表头部与选项卡 -->
        <div class="activity-header">
            <div class="activity-title">
                ⏱️ 时段活动曲线 ⓘ
            </div>
            <div id="day-selector-shell" class="day-selector-shell" title="在这里滚动鼠标滚轮可左右切换日期条">
                <div id="day-selector">
                    <div id="day-selector-indicator" class="day-selector-indicator"></div>
                    <!-- 按钮由 JS 动态生成 -->
                </div>
            </div>
        </div>
        
        <div id="activity-chart"></div>
    </div>
    <script src="https://cdn.jsdelivr.net/npm/echarts@5.5.0/dist/echarts.min.js"></script>
    <script>
        var daysData = {days_data_json};
        var chartDom = document.getElementById('activity-chart');
        var myChart = echarts.init(chartDom);
        var currentDayIndex = 0;
        var hasRenderedActivityChart = false;
        var selectorShell = document.getElementById('day-selector-shell');
        var selector = document.getElementById('day-selector');
        var indicator = document.getElementById('day-selector-indicator');
        
        selectorShell.addEventListener('wheel', function(e) {{
            if (Math.abs(e.deltaY) >= Math.abs(e.deltaX)) {{
                selectorShell.scrollLeft += e.deltaY;
                e.preventDefault();
            }}
        }}, {{ passive: false }});
        
        function moveDayIndicator(activeBtn) {{
            if (!activeBtn) return;
            indicator.style.width = activeBtn.offsetWidth + 'px';
            indicator.style.transform = 'translateX(' + activeBtn.offsetLeft + 'px)';
            var leftEdge = activeBtn.offsetLeft;
            var rightEdge = leftEdge + activeBtn.offsetWidth;
            if (leftEdge < selectorShell.scrollLeft) {{
                selectorShell.scrollTo({{ left: leftEdge - 8, behavior: 'smooth' }});
            }} else if (rightEdge > selectorShell.scrollLeft + selectorShell.clientWidth) {{
                selectorShell.scrollTo({{ left: rightEdge - selectorShell.clientWidth + 8, behavior: 'smooth' }});
            }}
        }}
        
        function refreshDayButtons(dayIndex) {{
            selector.querySelectorAll('.day-selector-btn').forEach(function(btn) {{
                var isActive = Number(btn.dataset.index) === dayIndex;
                btn.classList.toggle('active', isActive);
                if (isActive) {{
                    moveDayIndicator(btn);
                }}
            }});
        }}
        
        function buildDaySelector() {{
            daysData.forEach(function(day, index) {{
                var btn = document.createElement('div');
                btn.className = 'day-selector-btn';
                btn.dataset.index = index;
                btn.innerText = day.label;
                btn.onclick = function() {{
                    renderChart(index);
                }};
                selector.appendChild(btn);
            }});
            requestAnimationFrame(function() {{
                refreshDayButtons(currentDayIndex);
            }});
        }}
        
        function renderChart(dayIndex) {{
            currentDayIndex = dayIndex;
            var dayInfo = daysData[dayIndex];
            var hourly_counts = dayInfo.counts;
            var max_val = Math.max(...hourly_counts);
            if (max_val === 0) max_val = 1;
            
            if (hasRenderedActivityChart) {{
                chartDom.style.opacity = '0.72';
                chartDom.style.transform = 'translateX(14px)';
            }}
            
            var data = [];
            for (var i = 0; i <= 23; i++) {{
                var count = hourly_counts[i];
                var y = Math.sin((i - 6) / 24 * Math.PI * 2);
                data.push([i, y, count]);
            }}

            var option = {{
                backgroundColor: 'transparent',
                grid: {{ top: 40, bottom: 20, left: 20, right: 20, containLabel: true }},
                xAxis: {{
                    type: 'value',
                    min: 0, max: 23,
                    interval: 1,
                    axisLine: {{ show: false }},
                    splitLine: {{ show: false }},
                    axisTick: {{ show: false }},
                    axisLabel: {{
                        formatter: function (value) {{
                            if(value === 0) return '00:00';
                            if(value === 3) return '03:00';
                            if(value === 6) return '06:00';
                            if(value === 9) return '09:00';
                            if(value === 12) return '12:00';
                            if(value === 15) return '15:00';
                            if(value === 18) return '18:00';
                            if(value === 21) return '21:00';
                            if(value === 23) return '23:59';
                            return '';
                        }},
                        color: '#8b949e',
                        fontSize: 13,
                        fontFamily: 'monospace',
                        margin: 8
                    }}
                }},
                yAxis: {{
                    type: 'value',
                    min: -1.2, max: 1.5,
                    show: false
                }},
                series: [
                    {{
                        type: 'line',
                        data: data.map(function (item) {{ return [item[0], item[1]]; }}),
                        smooth: true,
                        symbol: 'none',
                        lineStyle: {{ color: '#444c56', width: 2 }},
                        z: 2, /* 明确线在下层 */
                        markLine: {{
                            symbol: ['none', 'none'],
                            label: {{ show: false }},
                            data: [
                                {{ yAxis: 0, lineStyle: {{ type: 'dashed', color: '#444c56', width: 1 }} }}
                            ]
                        }}
                    }},
                    {{
                        type: 'scatter',
                        data: data,
                        z: 4, /* 明确圆点在上层 */
                        symbolSize: function (data) {{
                            return 12 + (data[2] / max_val) * 16; 
                        }},
                        itemStyle: {{
                            color: function(params) {{
                                if (params.data[2] === 0) return 'rgba(255, 255, 255, 0.15)';
                                var opacity = 0.4 + (params.data[2] / max_val) * 0.6;
                                return 'rgba(255, 255, 255, ' + opacity + ')';
                            }}
                        }},
                        tooltip: {{
                            formatter: function(params) {{
                                var h = params.value[0];
                                var hStr1 = (h < 10 ? '0' + h : h) + ':00';
                                var hStr2 = (h < 10 ? '0' + h : h) + ':59';
                                return hStr1 + ' ~ ' + hStr2 + ' 录入/修改了 ' + params.value[2] + ' 次题目';
                            }}
                        }}
                    }},
                    // 太阳/月亮图标标记
                    {{
                        type: 'scatter',
                        data: [[6, 0, 0], [12, 1.2, 0], [18, 0, 0], [21, -0.7, 0]],
                        symbol: 'circle',
                        symbolSize: 0,
                        z: 3,
                        label: {{
                            show: true,
                            formatter: function(params) {{
                                if (params.data[0] === 6) return '🌅';
                                if (params.data[0] === 12) return '☀️';
                                if (params.data[0] === 18) return '🌇';
                                if (params.data[0] === 21) return '🌙';
                                return '';
                            }},
                            position: 'top',
                            distance: 14,
                            fontSize: 16
                        }}
                    }}
                ],
                tooltip: {{ 
                    trigger: 'item', 
                    backgroundColor: 'rgba(13, 17, 23, 0.9)', 
                    borderColor: '#30363d', 
                    textStyle: {{ color: '#c9d1d9' }},
                    formatter: function(params) {{
                        if (params.componentType === 'series' && params.seriesIndex === 1) {{
                            var h = params.value[0];
                            var hStr1 = (h < 10 ? '0' + h : h) + ':00';
                            var hStr2 = (h < 10 ? '0' + h : h) + ':59';
                            return hStr1 + ' ~ ' + hStr2 + ' 录入/修改了 ' + params.value[2] + ' 次题目';
                        }}
                    }}
                }}
            }};
            myChart.setOption(option, true);
            refreshDayButtons(dayIndex);
            requestAnimationFrame(function() {{
                chartDom.style.opacity = '1';
                chartDom.style.transform = 'translateX(0)';
            }});
            hasRenderedActivityChart = true;
        }}
        
        // 初始渲染今天
        buildDaySelector();
        renderChart(0);
        window.addEventListener('resize', function() {{
            myChart.resize();
            refreshDayButtons(currentDayIndex);
        }});
    </script>
    """
    return html

def generate_activity_curve_html(hourly_activity_by_day):
    today = datetime.date.today()
    days_data = []
    for i in range(6, -1, -1):
        d = today - datetime.timedelta(days=i)
        date_str = d.isoformat()
        if i == 0:
            label = "今天"
        elif i == 1:
            label = "昨天"
        else:
            label = d.strftime("%m-%d")

        hourly_counts = [hourly_activity_by_day.get(date_str, {}).get(str(h).zfill(2), 0) for h in range(24)]
        days_data.append({
            "label": label,
            "date": date_str,
            "counts": hourly_counts
        })

    timeline = []
    for day_index, day in enumerate(days_data):
        for hour, count in enumerate(day["counts"]):
            timeline.append({
                "dayIndex": day_index,
                "dayLabel": day["label"],
                "date": day["date"],
                "hour": hour,
                "count": count
            })

    days_data_json = json.dumps(days_data)
    timeline_json = json.dumps(timeline)
    visible_window = 24
    default_start = max(0, len(timeline) - visible_window)
    default_end = min(len(timeline) - 1, default_start + visible_window - 1)

    html = f"""
    <style>
        @keyframes activityFadeUp {{
            from {{ opacity: 0; transform: translateY(8px); }}
            to {{ opacity: 1; transform: translateY(0); }}
        }}
        .activity-card {{
            position: relative;
            width: 100%;
            height: 300px;
            background:
                radial-gradient(circle at 88% 10%, rgba(0, 122, 255, 0.10), transparent 12rem),
                linear-gradient(180deg, rgba(249, 250, 255, 0.96) 0%, rgba(235, 241, 251, 0.94) 100%);
            border-radius: 12px;
            border: 1px solid rgba(96, 125, 170, 0.18);
            padding: 10px;
            box-sizing: border-box;
            box-shadow: 0 14px 34px rgba(31, 35, 48, 0.08);
            transition: transform 0.16s ease, box-shadow 0.16s ease, border-color 0.16s ease;
            animation: activityFadeUp 0.4s ease both;
        }}
        .activity-card:hover {{
            transform: translateY(-2px);
            border-color: rgba(96, 125, 170, 0.28);
            box-shadow: 0 18px 44px rgba(31, 35, 48, 0.12);
        }}
        .activity-header {{
            position: absolute;
            top: 10px;
            left: 20px;
            right: 18px;
            z-index: 10;
            display: flex;
            align-items: center;
            gap: 14px;
            min-width: 0;
        }}
        .activity-title {{
            flex: 0 0 auto;
            color: #263241;
            font-size: 16px;
            font-weight: 700;
            white-space: nowrap;
            padding-right: 2px;
        }}
        .day-selector-shell {{
            position: relative;
            flex: 1 1 auto;
            min-width: 0;
            max-width: none;
            overflow: hidden;
            background:
                linear-gradient(180deg, rgba(255,255,255,0.92), rgba(241,245,249,0.78));
            padding: 4px;
            border-radius: 999px;
            border: 1px solid rgba(96, 125, 170, 0.16);
            box-shadow: inset 0 1px 1px rgba(255,255,255,0.72);
        }}
        #day-selector {{
            position: relative;
            display: flex;
            gap: 3px;
            min-width: 100%;
        }}
        .day-selector-indicator {{
            position: absolute;
            top: 0;
            left: 0;
            height: 100%;
            width: 0;
            border-radius: 999px;
            background: linear-gradient(180deg, rgba(59, 130, 246, 0.94), rgba(37, 99, 235, 0.78));
            box-shadow: 0 8px 20px rgba(37, 99, 235, 0.20), inset 0 1px 0 rgba(255,255,255,0.28);
            transform: translateX(0);
            transition: transform 0.24s cubic-bezier(.2,.8,.2,1), width 0.24s cubic-bezier(.2,.8,.2,1);
            z-index: 0;
            pointer-events: none;
        }}
        .day-selector-btn {{
            position: relative;
            z-index: 1;
            flex: 1 1 0;
            padding: 4px 10px;
            min-width: 54px;
            border-radius: 999px;
            color: #64748b;
            font-size: 12px;
            line-height: 18px;
            text-align: center;
            cursor: pointer;
            user-select: none;
            transition: color 0.18s ease, transform 0.18s ease;
        }}
        .day-selector-btn:hover {{
            color: #1d4ed8;
        }}
        .day-selector-btn.active {{
            color: #ffffff;
            transform: translateY(-0.5px);
            text-shadow: 0 1px 8px rgba(219, 234, 254, 0.32);
        }}
        .day-selector-btn.today {{
            min-width: 62px;
            font-weight: 700;
        }}
        @media (max-width: 760px) {{
            .activity-header {{
                align-items: flex-start;
                flex-direction: column;
                gap: 8px;
            }}
            .day-selector-shell {{
                flex-basis: auto;
                width: calc(100% - 2px);
                min-width: 0;
                max-width: none;
            }}
        }}
        #activity-chart {{
            width: 100%;
            height: 100%;
            transition: opacity 0.22s ease, transform 0.22s ease;
        }}
    </style>
    <div class="activity-card">
        <div class="activity-header">
            <div class="day-selector-shell" title="点击日期可快速跳转，拖动下方时间滚条可连续查看">
                <div id="day-selector">
                    <div id="day-selector-indicator" class="day-selector-indicator"></div>
                </div>
            </div>
        </div>
        <div id="activity-chart"></div>
    </div>
    <script>
        var daysData = {days_data_json};
        var timelineData = {timeline_json};
        var fixedWindowSize = {visible_window};
        var defaultStart = {default_start};
        var defaultEnd = {default_end};
        var chartDom = document.getElementById('activity-chart');
        var myChart;
        var currentDayIndex = daysData.length - 1;
        var hasRenderedActivityChart = false;
        var selector = document.getElementById('day-selector');
        var indicator = document.getElementById('day-selector-indicator');

        function moveDayIndicator(activeBtn) {{
            if (!activeBtn) return;
            indicator.style.width = activeBtn.offsetWidth + 'px';
            indicator.style.transform = 'translateX(' + activeBtn.offsetLeft + 'px)';
        }}

        function refreshDayButtons(dayIndex) {{
            selector.querySelectorAll('.day-selector-btn').forEach(function(btn) {{
                var isActive = Number(btn.dataset.index) === dayIndex;
                btn.classList.toggle('active', isActive);
                if (isActive) moveDayIndicator(btn);
            }});
        }}

        function buildDaySelector() {{
            daysData.forEach(function(day, index) {{
                var btn = document.createElement('div');
                btn.className = 'day-selector-btn';
                if (index === daysData.length - 1) btn.classList.add('today');
                btn.dataset.index = index;
                btn.innerText = day.label;
                btn.onclick = function() {{ jumpToDay(index); }};
                selector.appendChild(btn);
            }});
            requestAnimationFrame(function() {{ refreshDayButtons(currentDayIndex); }});
        }}

        function getVisibleDayIndexFromRange(startValue, endValue) {{
            var center = Math.round((Number(startValue) + Number(endValue)) / 2);
            center = Math.max(0, Math.min(timelineData.length - 1, center));
            return timelineData[center].dayIndex;
        }}

        function getZoomRange(dataZoomOption) {{
            var startValue = Number(dataZoomOption.startValue);
            var endValue = Number(dataZoomOption.endValue);
            if (Number.isFinite(startValue) && Number.isFinite(endValue)) {{
                return [startValue, endValue];
            }}
            var maxIndex = Math.max(0, timelineData.length - 1);
            var startPercent = Number.isFinite(Number(dataZoomOption.start)) ? Number(dataZoomOption.start) : 0;
            var endPercent = Number.isFinite(Number(dataZoomOption.end)) ? Number(dataZoomOption.end) : 100;
            return [
                Math.round(maxIndex * startPercent / 100),
                Math.round(maxIndex * endPercent / 100)
            ];
        }}

        function clampZoomStart(value) {{
            var maxStart = Math.max(0, timelineData.length - fixedWindowSize);
            var numericValue = Number(value);
            if (!Number.isFinite(numericValue)) numericValue = maxStart;
            return Math.max(0, Math.min(maxStart, Math.round(numericValue)));
        }}

        function dispatchFixedWindow(startValue) {{
            var safeStart = clampZoomStart(startValue);
            myChart.dispatchAction({{
                type: 'dataZoom',
                startValue: safeStart,
                endValue: Math.min(safeStart + fixedWindowSize - 1, timelineData.length - 1)
            }});
        }}

        function getVisibleSpan() {{
            var opt = myChart.getOption();
            if (!opt || !opt.dataZoom || !opt.dataZoom[0]) {{
                return defaultEnd - defaultStart + 1;
            }}
            var range = getZoomRange(opt.dataZoom[0]);
            return Math.max(1, range[1] - range[0] + 1);
        }}

        function getTimeLabelStep(visibleSpan) {{
            if (visibleSpan <= 18) return 1;
            if (visibleSpan <= 30) return 2;
            if (visibleSpan <= 48) return 3;
            if (visibleSpan <= 84) return 6;
            return 12;
        }}

        function jumpToDay(dayIndex) {{
            currentDayIndex = dayIndex;
            refreshDayButtons(dayIndex);
            if (!myChart) return renderLocalDay();
            var startValue = dayIndex * 24;
            dispatchFixedWindow(startValue);
        }}

        function renderLocalDay() {{
            const day = daysData[currentDayIndex];
            const width = Math.max(240, chartDom.clientWidth);
            const peak = Math.max(1, ...day.counts);
            const x = hour => 44 + (width - 68) * hour / 23;
            const y = count => 255 - 180 * count / peak;
            const points = day.counts.map((count, hour) => x(hour) + ',' + y(count)).join(' ');
            let svg = '<svg width="100%" height="100%" viewBox="0 0 ' + width + ' 300" role="img" aria-label="' + day.date + ' 每小时题目活动次数" font-size="12" fill="#625c75">';
            for (const value of new Set([0, Math.round(peak / 2), peak])) {{
                svg += '<path stroke="#dddbea" d="M44 ' + y(value) + ' H' + (width - 24) + '"/>';
                svg += '<text x="38" text-anchor="end" y="' + (y(value) + 4) + '">' + value + '</text>';
            }}
            svg += '<polyline fill="none" stroke="#7855be" stroke-width="2.5" points="' + points + '"/>';
            day.counts.forEach((count, hour) => {{
                if (hour % (width < 460 ? 6 : 3) === 0)
                    svg += '<text text-anchor="middle" x="' + x(hour) + '" y="278">' + hour + ':00</text>';
                svg += '<circle cx="' + x(hour) + '" cy="' + y(count) + '" r="3" fill="#7855be"><title>' + hour + ':00 · ' + count + ' 次</title></circle>';
            }});
            chartDom.innerHTML = svg + '</svg>';
        }}

        function renderChart() {{
            var maxVal = Math.max.apply(null, timelineData.map(function(item) {{ return item.count; }}));
            if (maxVal === 0) maxVal = 1;

            if (hasRenderedActivityChart) {{
                chartDom.style.opacity = '0.72';
                chartDom.style.transform = 'translateX(10px)';
            }}

            var lineData = timelineData.map(function(item, index) {{
                var y = Math.sin((item.hour - 6) / 24 * Math.PI * 2);
                return [index, y, item.count, item.dayLabel, item.date, item.hour];
            }});

            var iconData = [];
            var dayBoundaryData = [];
            timelineData.forEach(function(item, index) {{
                if (item.hour === 0) {{
                    dayBoundaryData.push({{
                        xAxis: index,
                        label: {{
                            show: true,
                            formatter: item.dayLabel,
                            position: 'insideStartTop',
                            distance: 18,
                            color: '#2563eb',
                            fontSize: 12,
                            fontWeight: 700,
                            backgroundColor: 'rgba(219, 234, 254, 0.88)',
                            borderRadius: 4,
                            padding: [2, 6]
                        }},
                        lineStyle: {{
                            color: 'rgba(37, 99, 235, 0.22)',
                            type: 'dashed',
                            width: 1
                        }}
                    }});
                }}
                if (item.hour === 6) iconData.push([index, 0, 0, item.dayLabel, item.date, item.hour, '🌅']);
                if (item.hour === 12) iconData.push([index, 1.2, 0, item.dayLabel, item.date, item.hour, '☀️']);
                if (item.hour === 18) iconData.push([index, 0, 0, item.dayLabel, item.date, item.hour, '🌆']);
                if (item.hour === 21) iconData.push([index, -0.7, 0, item.dayLabel, item.date, item.hour, '🌙']);
            }});

            var option = {{
                backgroundColor: 'transparent',
                animationDurationUpdate: 280,
                animationEasingUpdate: 'cubicOut',
                grid: {{ top: 50, bottom: 54, left: 20, right: 20, containLabel: true }},
                xAxis: {{
                    type: 'value',
                    min: 0,
                    max: timelineData.length - 1,
                    axisLine: {{ show: false }},
                    splitLine: {{ show: false }},
                    axisTick: {{ show: false }},
                    axisLabel: {{
                        formatter: function(value) {{
                            var idx = Math.round(value);
                            var item = timelineData[idx];
                            if (!item) return '';
                            if (Math.abs(value - idx) > 0.12) return '';
                            var step = getTimeLabelStep(getVisibleSpan());
                            if (idx % step !== 0) return '';
                            if (item.hour === 0 && step > 3) return '';
                            return (item.hour < 10 ? '0' + item.hour : item.hour) + ':00';
                        }},
                        hideOverlap: true,
                        showMinLabel: false,
                        showMaxLabel: false,
                        color: '#64748b',
                        fontSize: 12,
                        fontFamily: 'monospace',
                        margin: 8
                    }}
                }},
                yAxis: {{
                    type: 'value',
                    min: -1.2,
                    max: 1.5,
                    show: false
                }},
                dataZoom: [
                    {{
                        type: 'inside',
                        xAxisIndex: 0,
                        filterMode: 'none',
                        zoomOnMouseWheel: false,
                        moveOnMouseWheel: false,
                        moveOnMouseMove: true,
                        preventDefaultMouseMove: true,
                        zoomLock: true,
                        minValueSpan: fixedWindowSize - 1,
                        maxValueSpan: fixedWindowSize - 1,
                        startValue: defaultStart,
                        endValue: defaultEnd
                    }},
                    {{
                        type: 'slider',
                        xAxisIndex: 0,
                        filterMode: 'none',
                        zoomLock: true,
                        minValueSpan: fixedWindowSize - 1,
                        maxValueSpan: fixedWindowSize - 1,
                        height: 18,
                        bottom: 8,
                        startValue: defaultStart,
                        endValue: defaultEnd,
                        borderColor: 'rgba(96, 125, 170, 0.22)',
                        backgroundColor: 'rgba(148, 163, 184, 0.14)',
                        fillerColor: 'rgba(59, 130, 246, 0.22)',
                        dataBackground: {{
                            lineStyle: {{ color: 'rgba(100, 116, 139, 0.30)' }},
                            areaStyle: {{ color: 'rgba(148, 163, 184, 0.12)' }}
                        }},
                        selectedDataBackground: {{
                            lineStyle: {{ color: 'rgba(37, 99, 235, 0.55)' }},
                            areaStyle: {{ color: 'rgba(59, 130, 246, 0.18)' }}
                        }},
                        handleSize: '110%',
                        handleStyle: {{
                            color: '#2563eb',
                            borderColor: 'rgba(37, 99, 235, 0.72)',
                            shadowBlur: 8,
                            shadowColor: 'rgba(37, 99, 235, 0.24)'
                        }},
                        moveHandleSize: 6,
                        textStyle: {{ color: '#64748b', fontSize: 10 }}
                    }}
                ],
                series: [
                    {{
                        type: 'line',
                        data: lineData.map(function(item) {{ return [item[0], item[1]]; }}),
                        smooth: true,
                        symbol: 'none',
                        lineStyle: {{ color: 'rgba(71, 85, 105, 0.44)', width: 2 }},
                        z: 2,
                        markLine: {{
                            symbol: ['none', 'none'],
                            label: {{ show: false }},
                            data: [
                                {{ yAxis: 0, lineStyle: {{ type: 'dashed', color: 'rgba(71, 85, 105, 0.32)', width: 1 }} }}
                            ].concat(dayBoundaryData)
                        }}
                    }},
                    {{
                        type: 'scatter',
                        data: lineData,
                        z: 4,
                        symbolSize: function(data) {{
                            return 12 + (data[2] / maxVal) * 16;
                        }},
                        itemStyle: {{
                            color: function(params) {{
                                if (params.data[2] === 0) return 'rgba(71, 85, 105, 0.22)';
                                var opacity = 0.4 + (params.data[2] / maxVal) * 0.6;
                                return 'rgba(37, 99, 235, ' + opacity + ')';
                            }}
                        }}
                    }},
                    {{
                        type: 'scatter',
                        data: iconData,
                        symbol: 'circle',
                        symbolSize: 0,
                        z: 3,
                        label: {{
                            show: true,
                            formatter: function(params) {{ return params.data[6] || ''; }},
                            position: 'top',
                            distance: 14,
                            fontSize: 16
                        }}
                    }}
                ],
                tooltip: {{
                    trigger: 'item',
                    backgroundColor: 'rgba(255, 255, 255, 0.94)',
                    borderColor: 'rgba(96, 125, 170, 0.22)',
                    textStyle: {{ color: '#263241' }},
                    formatter: function(params) {{
                        if (params.componentType === 'series' && params.seriesIndex === 1) {{
                            var h = params.value[5];
                            var hStr1 = (h < 10 ? '0' + h : h) + ':00';
                            var hStr2 = (h < 10 ? '0' + h : h) + ':59';
                            return params.value[3] + ' ' + hStr1 + ' ~ ' + hStr2 + '<br/>录入/修改了 ' + params.value[2] + ' 次题目';
                        }}
                        return '';
                    }}
                }}
            }};

            myChart.setOption(option, true);
            requestAnimationFrame(function() {{
                chartDom.style.opacity = '1';
                chartDom.style.transform = 'translateX(0)';
            }});
            hasRenderedActivityChart = true;
        }}

        function syncActivityWindow() {{
            var dz = myChart.getOption().dataZoom[0];
            if (!dz) return;
            var range = getZoomRange(dz);
            var rangeSpan = range[1] - range[0] + 1;
            if (rangeSpan !== fixedWindowSize) {{
                var safeStart = clampZoomStart(range[0]);
                myChart.dispatchAction({{
                    type: 'dataZoom',
                    startValue: safeStart,
                    endValue: Math.min(safeStart + fixedWindowSize - 1, timelineData.length - 1)
                }});
                range = [safeStart, Math.min(safeStart + fixedWindowSize - 1, timelineData.length - 1)];
            }}
            var dayIndex = getVisibleDayIndexFromRange(range[0], range[1]);
            if (dayIndex !== currentDayIndex) {{
                currentDayIndex = dayIndex;
                refreshDayButtons(dayIndex);
            }}
            myChart.setOption({{ xAxis: {{ axisLabel: {{}} }} }});
        }}

        buildDaySelector();
        renderLocalDay();
        const library = document.createElement('script');
        library.src = 'https://cdn.jsdelivr.net/npm/echarts@5.5.0/dist/echarts.min.js';
        library.onload = () => {{
            chartDom.replaceChildren();
            myChart = echarts.init(chartDom, 'dark');
            myChart.on('dataZoom', syncActivityWindow);
            renderChart();
            jumpToDay(currentDayIndex);
        }};
        document.head.appendChild(library);
        window.addEventListener('resize', function() {{
            if (myChart) myChart.resize();
            else renderLocalDay();
            refreshDayButtons(currentDayIndex);
        }});
    </script>
    """
    return html

def generate_echarts_bar_html(data_dict, title):
    if not data_dict:
        return "<div style='color: gray;'>暂无数据</div>"
    
    # 排序
    sorted_items = sorted(data_dict.items(), key=lambda x: x[1], reverse=True)
    labels = [x[0] for x in sorted_items]
    values = [x[1] for x in sorted_items]
    bar_colors = [
        "#dcd2f6", "#d3c6f2", "#c9b9ed", "#beace8",
        "#b39fe2", "#a792dd", "#9c85d7", "#9078d1",
        "#8470cc", "#7768c7", "#6a61c2", "#5b5cbd",
        "#4e5cb7", "#435db1", "#385eab", "#2f5fa5",
    ]
    
    html = f"""
    <style>
        @keyframes chartPanelFadeUp {{
            from {{ opacity: 0; transform: translateY(8px); }}
            to {{ opacity: 1; transform: translateY(0); }}
        }}
        .echarts-panel {{
            width: 100%;
            height: 350px;
            padding: 10px 12px 6px;
            box-sizing: border-box;
            border-radius: 12px;
            border: 1px solid rgba(109, 40, 217, 0.10);
            background:
                linear-gradient(180deg, rgba(255,255,255,0.90), rgba(255,255,255,0.72)),
                rgba(255,255,255,0.82);
            box-shadow: 0 10px 30px rgba(31, 35, 48, 0.06);
            transition: transform 0.16s ease, box-shadow 0.16s ease, border-color 0.16s ease;
            animation: chartPanelFadeUp 0.4s ease both;
        }}
        .echarts-panel:hover {{
            transform: translateY(-2px);
            border-color: rgba(109, 40, 217, 0.18);
            box-shadow: 0 16px 40px rgba(31, 35, 48, 0.10);
        }}
        #bar-chart {{
            width: 100%;
            height: 100%;
        }}
    </style>
    <div class="echarts-panel"><div id="bar-chart"></div></div>
    <script src="https://cdn.jsdelivr.net/npm/echarts@5.5.0/dist/echarts.min.js"></script>
    <script>
        var barColors = {json.dumps(bar_colors)};
        var chartDom = document.getElementById('bar-chart');
        var myChart = echarts.init(chartDom);
        var option = {{
            tooltip: {{ trigger: 'axis', axisPointer: {{ type: 'shadow' }} }},
            animationDuration: 800,
            animationEasing: 'cubicOut',
            grid: {{ left: '3%', right: '4%', bottom: '3%', top: '10%', containLabel: true }},
            xAxis: {{
                type: 'category',
                data: {json.dumps(labels)},
                axisLabel: {{ interval: 0, rotate: 30, color: '#31333F', fontWeight: 'bold' }},
                axisLine: {{ lineStyle: {{ color: '#ccc' }} }}
            }},
            yAxis: {{
                type: 'value',
                splitLine: {{ lineStyle: {{ color: '#eee', type: 'dashed' }} }},
                axisLabel: {{ color: '#31333F', fontWeight: 'bold' }}
            }},
            series: [{{
                data: {json.dumps(values)},
                type: 'bar',
                barWidth: '40%',
                itemStyle: {{
                    borderRadius: [6, 6, 0, 0],
                    color: function(params) {{
                        return barColors[params.dataIndex % barColors.length];
                    }}
                }}
            }}]
        }};
        myChart.setOption(option);
        window.addEventListener('resize', function() {{ myChart.resize(); }});
    </script>
    """
    return html

def generate_echarts_pie_html(data_dict, diff_dict, title):
    if not data_dict and not diff_dict:
        return "<div style='color: gray;'>暂无数据</div>"
    
    # 内圈：题型占比
    pie_data_inner = []
    if data_dict:
        for k, v in data_dict.items():
            if isinstance(k, dict): k = str(k)
            pie_data_inner.append({"name": k, "value": v})
            
    # 外圈：难度分布
    pie_data_outer = []
    if diff_dict:
        for k, v in diff_dict.items():
            if isinstance(k, dict): k = str(k)
            pie_data_outer.append({"name": k, "value": v})
    
    html = f"""
    <style>
        @keyframes piePanelFadeUp {{
            from {{ opacity: 0; transform: translateY(8px); }}
            to {{ opacity: 1; transform: translateY(0); }}
        }}
        .pie-panel {{
            width: 100%;
            height: 350px;
            padding: 10px 12px 6px;
            box-sizing: border-box;
            border-radius: 12px;
            border: 1px solid rgba(109, 40, 217, 0.10);
            background:
                linear-gradient(180deg, rgba(255,255,255,0.90), rgba(255,255,255,0.72)),
                rgba(255,255,255,0.82);
            box-shadow: 0 10px 30px rgba(31, 35, 48, 0.06);
            transition: transform 0.16s ease, box-shadow 0.16s ease, border-color 0.16s ease;
            animation: piePanelFadeUp 0.4s ease both;
        }}
        .pie-panel:hover {{
            transform: translateY(-2px);
            border-color: rgba(109, 40, 217, 0.18);
            box-shadow: 0 16px 40px rgba(31, 35, 48, 0.10);
        }}
        #pie-chart {{
            width: 100%;
            height: 100%;
        }}
    </style>
    <div class="pie-panel"><div id="pie-chart"></div></div>
    <script src="https://cdn.jsdelivr.net/npm/echarts@5.5.0/dist/echarts.min.js"></script>
    <script>
        var chartDom = document.getElementById('pie-chart');
        var myChart = echarts.init(chartDom);
        var option = {{
            animationDuration: 850,
            animationEasing: 'cubicOut',
            tooltip: {{ trigger: 'item', formatter: '{{a}} <br/>{{b}}: {{c}} ({{d}}%)' }},
            legend: [
                {{ top: '0%', left: 'center', textStyle: {{ color: '#31333F', fontWeight: 'bold' }}, data: {json.dumps([item['name'] for item in pie_data_inner])} }},
                {{ top: '6%', left: 'center', textStyle: {{ color: '#31333F', fontWeight: 'bold' }}, data: {json.dumps([item['name'] for item in pie_data_outer])} }}
            ],
            color: ['#8b5cf6', '#3b82f6', '#ec4899', '#10b981', '#f59e0b', '#f97316', '#ef4444', '#14b8a6', '#8b5cf6'],
            series: [
                {{
                    name: '题型分布',
                    type: 'pie',
                    selectedMode: 'single',
                    radius: [0, '40%'],
                    center: ['50%', '58%'],
                    label: {{ position: 'inner', fontSize: 13, fontWeight: 'bold', color: '#fff' }},
                    labelLine: {{ show: false }},
                    data: {json.dumps(pie_data_inner)}
                }},
                {{
                    name: '难度星级分布',
                    type: 'pie',
                    radius: ['55%', '75%'],
                    center: ['50%', '58%'],
                    itemStyle: {{ borderRadius: 4, borderColor: '#ffffff', borderWidth: 2 }},
                    label: {{
                        formatter: '{{b|{{b}}}}\\n{{c|{{c}}道}}',
                        rich: {{
                            b: {{ color: '#31333F', fontSize: 13, fontWeight: 'bold', lineHeight: 20 }},
                            c: {{ color: '#555555', fontSize: 12, fontWeight: 'bold' }}
                        }}
                    }},
                    data: {json.dumps(pie_data_outer)}
                }}
            ]
        }};
        myChart.setOption(option);
        window.addEventListener('resize', function() {{ myChart.resize(); }});
    </script>
    """
    return html


def generate_echarts_donut_html(data_dict, title):
    """Render one clean donut chart for a single categorical distribution."""
    if not data_dict:
        return "<div style='color: gray; padding: 24px;'>暂无数据</div>"
    items = [
        {"name": str(key), "value": int(value or 0)}
        for key, value in data_dict.items()
        if int(value or 0) > 0
    ]
    if not items:
        return "<div style='color: gray; padding: 24px;'>暂无数据</div>"
    items.sort(key=lambda item: (-item["value"], item["name"]))
    colors = ["#2563eb", "#16a34a", "#ea580c", "#dc2626", "#7c3aed", "#0891b2", "#db2777", "#64748b"]
    total = sum(item["value"] for item in items)
    return f"""
    <style>
        .single-donut-panel {{
            width: 100%; height: 350px; padding: 10px 12px 6px;
            box-sizing: border-box; border-radius: 12px;
            border: 1px solid rgba(109, 40, 217, 0.10);
            background: linear-gradient(180deg, rgba(255,255,255,0.90), rgba(255,255,255,0.72));
            box-shadow: 0 10px 30px rgba(31, 35, 48, 0.06);
        }}
        #single-donut-chart {{ width: 100%; height: 100%; }}
    </style>
    <div class="single-donut-panel"><div id="single-donut-chart"></div></div>
    <script src="https://cdn.jsdelivr.net/npm/echarts@5.5.0/dist/echarts.min.js"></script>
    <script>
        const donutChart = echarts.init(document.getElementById('single-donut-chart'));
        donutChart.setOption({{
            animationDuration: 700,
            tooltip: {{ trigger: 'item', formatter: '{{b}}: {{c}} ({{d}}%)' }},
            title: {{
                text: {json.dumps(f"{total:,}", ensure_ascii=False)},
                subtext: {json.dumps(title, ensure_ascii=False)},
                left: 'center', top: '31%',
                textStyle: {{ color: '#1f2937', fontSize: 25, fontWeight: 700 }},
                subtextStyle: {{ color: '#64748b', fontSize: 13 }}
            }},
            legend: {{ show: false }},
            color: {json.dumps(colors)},
            series: [{{
                name: {json.dumps(title, ensure_ascii=False)}, type: 'pie', radius: ['42%', '72%'],
                center: ['50%', '43%'], itemStyle: {{ borderColor: '#fff', borderWidth: 2, borderRadius: 4 }},
                label: {{ show: true, formatter: '{{b}}\\n{{c}}道', fontWeight: '600' }},
                data: {json.dumps(items, ensure_ascii=False)}
            }}]
        }});
        window.addEventListener('resize', () => donutChart.resize());
    </script>
    """


def generate_echarts_nested_donut_html(primary_counts, coverage_counts, total_questions, title):
    """Render mutually-exclusive primary counts and all-topic coverage in two rings."""
    if not total_questions or not primary_counts and not coverage_counts:
        return "<div style='color: gray; padding: 24px;'>暂无数据</div>"

    names = sorted(
        set(primary_counts or {}) | set(coverage_counts or {}),
        key=lambda name: (-(coverage_counts or {}).get(name, 0), str(name)),
    )
    colors = ["#2563eb", "#16a34a", "#ea580c", "#dc2626", "#7c3aed", "#0891b2", "#db2777", "#64748b"]
    primary_items = [
        {"name": str(name), "value": int((primary_counts or {}).get(name, 0) or 0)}
        for name in names
        if int((primary_counts or {}).get(name, 0) or 0) > 0
    ]
    coverage_items = [
        {
            "name": str(name),
            "value": int((coverage_counts or {}).get(name, 0) or 0),
            "coveragePercent": round(int((coverage_counts or {}).get(name, 0) or 0) / total_questions * 100, 1),
        }
        for name in names
        if int((coverage_counts or {}).get(name, 0) or 0) > 0
    ]
    return f"""
    <style>
        .nested-donut-panel {{
            width: 100%; height: 350px; padding: 10px 12px 6px;
            box-sizing: border-box; border-radius: 12px;
            border: 1px solid rgba(109, 40, 217, 0.10);
            background: linear-gradient(180deg, rgba(255,255,255,0.90), rgba(255,255,255,0.72));
            box-shadow: 0 10px 30px rgba(31, 35, 48, 0.06);
        }}
        #nested-donut-chart {{ width: 100%; height: 100%; }}
    </style>
    <div class="nested-donut-panel"><div id="nested-donut-chart"></div></div>
    <script src="https://cdn.jsdelivr.net/npm/echarts@5.5.0/dist/echarts.min.js"></script>
    <script>
        const subjectChart = echarts.init(document.getElementById('nested-donut-chart'));
        subjectChart.setOption({{
            animationDuration: 500,
            color: {json.dumps(colors)},
            title: {{
                text: {json.dumps(f"{int(total_questions):,}")},
                subtext: {json.dumps(title, ensure_ascii=False)},
                left: 'center', top: '40%',
                textStyle: {{ color: '#1f2937', fontSize: 25, fontWeight: 700 }},
                subtextStyle: {{ color: '#64748b', fontSize: 13 }}
            }},
            tooltip: {{
                trigger: 'item',
                formatter: function(params) {{
                    if (params.seriesIndex === 0) return params.name + ': ' + params.value + ' 道主板块题目';
                    return params.name + ': 覆盖 ' + params.value + ' 道（占全部题目 ' + params.data.coveragePercent + '%）';
                }}
            }},
            legend: {{ show: false }},
            series: [
                {{
                    name: '主板块题数', type: 'pie', radius: ['35%', '53%'], center: ['50%', '48%'],
                    itemStyle: {{ borderColor: '#fff', borderWidth: 2 }},
                    label: {{ show: true, position: 'inside', formatter: '{{c}}', color: '#fff', fontWeight: 700, fontSize: 11 }},
                    labelLine: {{ show: false }},
                    data: {json.dumps(primary_items, ensure_ascii=False)}
                }},
                {{
                    name: '板块覆盖率', type: 'pie', radius: ['62%', '80%'], center: ['50%', '48%'],
                    itemStyle: {{ borderColor: '#fff', borderWidth: 2 }},
                    label: {{
                        show: true, formatter: function(params) {{ return params.name + '\\n' + params.data.coveragePercent + '%'; }},
                        fontWeight: 600, fontSize: 11, lineHeight: 13, edgeDistance: '4%'
                    }},
                    labelLayout: {{ hideOverlap: true, moveOverlap: 'shiftY', bleedMargin: 4 }},
                    labelLine: {{ show: true, length: 7, length2: 8, smooth: false }},
                    data: {json.dumps(coverage_items, ensure_ascii=False)}
                }}
            ]
        }});
        window.addEventListener('resize', () => subjectChart.resize());
    </script>
    """
