document.addEventListener('DOMContentLoaded', function() {
    loadLastUpdateTime();
    loadHistory();
});

// 获取数据库最新更新时间
async function loadLastUpdateTime() {
    try {
        const response = await fetch('/api/last-update');
        const data = await response.json();
        const updateTime = data.last_update;
        
        if (updateTime) {
            // 格式化时间：YYYY-MM-DD HH:MM:SS
            const formattedTime = formatDateTime(updateTime);
            document.getElementById('subtitle').textContent = `更新时间：${formattedTime}`;
        } else {
            document.getElementById('subtitle').textContent = '更新时间：暂无数据';
        }
    } catch (error) {
        console.error('Error loading update time:', error);
        document.getElementById('subtitle').textContent = '更新时间：加载失败';
    }
}

// 格式化日期时间
function formatDateTime(datetimeStr) {
    // 处理 SQLite 的 datetime 格式：YYYY-MM-DD HH:MM:SS
    const date = new Date(datetimeStr.replace(' ', 'T'));
    const year = date.getFullYear();
    const month = String(date.getMonth() + 1).padStart(2, '0');
    const day = String(date.getDate()).padStart(2, '0');
    const hours = String(date.getHours()).padStart(2, '0');
    const minutes = String(date.getMinutes()).padStart(2, '0');
    const seconds = String(date.getSeconds()).padStart(2, '0');
    return `${year}-${month}-${day} ${hours}:${minutes}:${seconds}`;
}

function formatScore(value) {
    return Math.round(value);
}

function displayDate(item) {
    return item.feature_trade_date || item.date;
}

async function loadHistory() {
    const historyLoading = document.getElementById('historyLoading');
    const historyList = document.getElementById('historyList');

    historyLoading.style.display = 'flex';

    try {
        const response = await fetch('/api/history');
        const data = await response.json();
        
        if (data.length === 0) {
            historyList.innerHTML = '<p class="empty-message">暂无历史数据</p>';
        } else {
            const groupedData = groupByMonth(data);
            const currentMonth = new Date().toISOString().slice(0, 7);
            
            historyList.innerHTML = Object.entries(groupedData)
                .sort(([a], [b]) => b.localeCompare(a))
                .map(([month, items]) => {
                    const isCurrentMonth = month === currentMonth;
                    const [year, monthNum] = month.split('-');
                    const monthName = `${year}年${parseInt(monthNum)}月推荐`;
                    
                    return `
                    <div class="month-group">
                        <div class="month-header" onclick="toggleMonth('${month}')">
                            <span class="month-title">${monthName}</span>
                            <span class="month-arrow ${isCurrentMonth ? 'expanded' : ''}">▼</span>
                        </div>
                        <div class="month-content" id="month-${month}" ${isCurrentMonth ? '' : 'style="display: none;"'}>
                            ${items.map(item => {
                                const factors = item.factor_scores || {};
                                const confidence = item.confidence !== undefined ? Math.round(item.confidence * 100) : 'N/A';
                                return `
                                <div class="history-item">
                                    <div class="history-header">
                                        <span class="history-date">📅 ${displayDate(item)}</span>
                                        <span class="history-score">${formatScore(item.score)}</span>
                                    </div>
                                    <div class="history-stock">
                                        <span class="history-code">${item.ticker}</span>
                                        <span class="history-name">${item.name}</span>
                                        <span class="stock-sector">${item.sector}</span>
                                    </div>
                                    <div class="history-confidence">
                                        <span class="history-confidence-label">置信度</span>
                                        <span class="history-confidence-value">${confidence}%</span>
                                    </div>
                                    <div class="history-factors">
                                        <div class="factor-item">
                                            <span class="factor-label">市场</span>
                                            <span class="factor-value">${formatScore(factors.market || 0)}</span>
                                        </div>
                                        <div class="factor-item">
                                            <span class="factor-label">行业</span>
                                            <span class="factor-value">${formatScore(factors.sector || 0)}</span>
                                        </div>
                                        <div class="factor-item">
                                            <span class="factor-label">轮动</span>
                                            <span class="factor-value">${formatScore(factors.rotation || 0)}</span>
                                        </div>
                                        <div class="factor-item">
                                            <span class="factor-label">催化</span>
                                            <span class="factor-value">${formatScore(factors.overnight || 0)}</span>
                                        </div>
                                        <div class="factor-item">
                                            <span class="factor-label">形态</span>
                                            <span class="factor-value">${formatScore(factors.setup_quality || 0)}</span>
                                        </div>
                                        <div class="factor-item">
                                            <span class="factor-label">流动</span>
                                            <span class="factor-value">${formatScore(factors.liquidity || 0)}</span>
                                        </div>
                                    </div>
                                    <div class="history-reasons">
                                        ${item.reasons.map(r => `<span style="background: linear-gradient(135deg, #dcfce7 0%, #bbf7d0 100%); color: #166534; padding: 4px 10px; border-radius: 12px; font-size: 0.75rem; font-weight: 500;">${r}</span>`).join('')}
                                    </div>
                                </div>
                                `;
                            }).join('')}
                        </div>
                    </div>
                    `;
                }).join('');
        }
    } catch (error) {
        console.error('Error loading history:', error);
        historyList.innerHTML = '<p class="empty-message">加载历史数据失败</p>';
    } finally {
        historyLoading.style.display = 'none';
    }
}

function groupByMonth(data) {
    return data.reduce((groups, item) => {
        const month = displayDate(item).slice(0, 7);
        if (!groups[month]) {
            groups[month] = [];
        }
        groups[month].push(item);
        return groups;
    }, {});
}

function toggleMonth(month) {
    const content = document.getElementById(`month-${month}`);
    const arrow = content.parentElement.querySelector('.month-arrow');
    
    if (content.style.display === 'none') {
        content.style.display = 'block';
        arrow.classList.add('expanded');
    } else {
        content.style.display = 'none';
        arrow.classList.remove('expanded');
    }
}