document.addEventListener('DOMContentLoaded', () => {
    // --- DOM 요소 ---
    const categoryItems = document.querySelectorAll('.category-item');
    const dashboardView = document.getElementById('dashboard-view');
    const emailListView = document.getElementById('email-list-view');
    const emailListTitle = document.getElementById('email-list-title');
    const dashboardGrid = document.querySelector('.dashboard-grid');
    const emailList = document.querySelector('.email-list');
    const userProfile = document.querySelector('.user-profile > img');
    const profilePopup = document.querySelector('.profile-popup');
    const emailActions = document.querySelector('.email-actions');
    const selectAllCheckbox = document.getElementById('select-all-checkbox');
    const deleteBtn = document.getElementById('delete-btn');
    const classifyBtn = document.querySelector('.btn-main-action');
    const fetchBtn = document.getElementById('fetch-emails-btn'); // '메일 가져오기' 버튼 추가
    
    // 이메일 상세 보기 모달 요소
    const detailModal = document.getElementById('email-detail-modal');
    const modalSubject = document.getElementById('modal-subject');
    const modalSender = document.getElementById('modal-sender');
    const modalDate = document.getElementById('modal-date');
    const modalBody = document.getElementById('modal-body');
    const closeDetailModalBtn = document.getElementById('close-detail-modal-btn');
    // ------------------------------------

    // --- 함수 ---
    function showLoading(element) { 
        element.innerHTML = '<p class="loading-text">데이터를 불러오는 중입니다...</p>';
    }

    async function renderDashboard() {
        showLoading(dashboardGrid);
        try {
            const response = await fetch('/api/stats');
            const result = await response.json();
            if (result.status !== 'success') throw new Error(result.message);
            const stats = result.data;
            dashboardGrid.innerHTML = '';
            if (!stats || stats.length === 0) {
                dashboardGrid.innerHTML = '<p style="text-align: center; color: var(--text-secondary);">표시할 통계 데이터가 없습니다.</p>'; return;
            }
            const orderedStats = [];
            categoryItems.forEach(item => {
                const categoryId = item.dataset.category;
                // 'all' 카테고리는 통계에 포함시키지 않음
                if (categoryId !== 'all') {
                    const statData = stats.find(s => s.id === categoryId);
                    if (statData) orderedStats.push(statData);
                }
            });
            orderedStats.forEach(stat => {
                const card = document.createElement('div');
                card.className = 'stat-card';
                card.innerHTML = `<h3>${stat.name}</h3><div class="donut-chart" style="--percentage: ${stat.percentage}%"><div class="chart-center-text">${stat.percentage}%</div></div>`;
                dashboardGrid.appendChild(card);
            });
        } catch (error) {
            console.error('대시보드 통계 로딩 오류:', error);
            dashboardGrid.innerHTML = '<p class="error-text">통계 데이터를 불러오는 데 실패했습니다.</p>';
        }
     }

    async function renderEmailList(category) {
        const categoryItem = document.querySelector(`.category-item[data-category="${category}"]`);
        const categoryName = getCategoryName(categoryItem);
        emailListTitle.textContent = `${categoryName} 메일 목록`;
        showLoading(emailList);
        if (category === 'all') { emailActions.classList.remove('show'); } else { emailActions.classList.add('show'); }
        selectAllCheckbox.checked = false;
        try {
            const response = await fetch(`/api/emails/${category}`);
            const result = await response.json();
            if (result.status !== 'success') throw new Error(result.message);
            const emails = result.data;
            emailList.innerHTML = '';
            if (!emails || emails.length === 0) { emailList.innerHTML = '<li>해당 카테고리의 메일이 없습니다.</li>'; return; }
            emails.forEach(email => {
                const item = document.createElement('li');
                item.className = 'email-item';
                item.dataset.emailId = email.id; // mailNum을 저장
                const checkboxHTML = `<input type="checkbox" class="email-checkbox" data-id="${email.id}">`;
                item.innerHTML = `${checkboxHTML}<div class="email-sender">${email.sender || ''}</div><div class="email-subject">${email.subject || ''}</div><div class="email-date">${email.date || ''}</div>`;
                emailList.appendChild(item);
            });
        } catch (error) {
            console.error(`${category} 이메일 목록 로딩 오류:`, error);
            emailList.innerHTML = '<li class="error-text">메일 목록을 불러오는 데 실패했습니다.</li>';
        }
    }

    function getCategoryName(categoryItem) {
        // categoryItem이 null인 경우 빈 문자열 반환 (오류 방지)
        if (!categoryItem) return ''; 
        for (const node of categoryItem.childNodes) {
            if (node.nodeType === Node.TEXT_NODE && node.textContent.trim().length > 0) {
                return node.textContent.trim();
            }
        }
        return '';
     }

    function switchView(category) {
        document.querySelectorAll('.category-item').forEach(i => i.classList.remove('active'));
        const activeItem = document.querySelector(`.category-item[data-category="${category}"]`);
        if(activeItem) activeItem.classList.add('active');
        
        if (category === 'all') { 
            dashboardView.classList.add('active'); 
            emailListView.classList.remove('active'); 
            renderDashboard(); 
        } else { 
            dashboardView.classList.remove('active'); 
            emailListView.classList.add('active'); 
            renderEmailList(category); 
        }
     }

    // 이메일 상세 정보 모달을 열고 데이터를 채우는 함수
    async function openEmailDetailModal(mailNum) {
        modalSubject.textContent = '로딩 중...';
        modalSender.textContent = '';
        modalDate.textContent = '';
        modalBody.textContent = '메일 내용을 불러오는 중입니다...';
        detailModal.classList.add('show');

        try {
            const response = await fetch(`/api/email-detail/${mailNum}`);
            const result = await response.json();
            if (result.status !== 'success') throw new Error(result.message);
            const detail = result.data;
            modalSubject.textContent = detail.title || '(제목 없음)';
            modalSender.textContent = detail.sender || '(발신자 없음)';
            modalDate.textContent = detail.date || '';
            // 본문 내용 (개행 문자 \n을 <br>로 변경하여 HTML로 표시)
            modalBody.innerHTML = (detail.detail || '(본문 내용 없음)').replace(/\n/g, '<br>'); 
        } catch (error) {
            console.error('메일 상세 정보 로딩 오류:', error);
            modalBody.textContent = '메일 내용을 불러오는 데 실패했습니다.';
        }
    }

    // 이메일 상세 정보 모달을 닫는 함수
    function closeEmailDetailModal() {
        detailModal.classList.remove('show');
    }

    // --- 이벤트 리스너 ---
    categoryItems.forEach(item => { 
        item.addEventListener('click', () => switchView(item.dataset.category));
    });

    userProfile.addEventListener('click', (e) => { 
        e.stopPropagation(); profilePopup.classList.toggle('show');
    });

    document.addEventListener('click', () => { 
        if (profilePopup.classList.contains('show')) profilePopup.classList.remove('show');
    });

    selectAllCheckbox.addEventListener('change', (e) => { 
        emailList.querySelectorAll('.email-checkbox').forEach(c => c.checked = e.target.checked);
    });

    deleteBtn.addEventListener('click', async () => { 
        const checkedBoxes = emailList.querySelectorAll('.email-checkbox:checked');
        if (checkedBoxes.length === 0) { alert('삭제할 메일을 선택하세요.'); return; }
        const activeCategory = document.querySelector('.category-item.active')?.dataset.category; // ?. 추가 (오류 방지)
        if (!activeCategory) return; // 활성 카테고리가 없으면 중단

        const emailIds = Array.from(checkedBoxes).map(cb => cb.dataset.id);
        if (confirm(`${emailIds.length}개의 메일을 영구적으로 삭제하시겠습니까?`)) {
            try {
                const response = await fetch('/api/emails/delete', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ email_ids: emailIds }), });
                const result = await response.json();
                alert(result.message);
                if (result.status === 'success') switchView(activeCategory);
            } catch (error) { console.error('삭제 API 호출 오류:', error); alert('메일 삭제 중 오류가 발생했습니다.'); }
        }
    });

    if (fetchBtn) { 
        fetchBtn.addEventListener('click', () => {
            fetchBtn.disabled = true; fetchBtn.innerHTML = `<span class="material-symbols-outlined">hourglass_top</span> 가져오는 중...`;
            fetch('/api/fetch-emails', { method: 'POST' })
            .then(res => res.json()).then(data => {
                alert(data.message + "\n\n작업 완료 후 새로고침됩니다.");
                // 실제 작업 시간은 알 수 없으므로, 일단 2분 후 새로고침
                setTimeout(() => location.reload(), 120000); // 2분 후
            }).catch(error => { console.error('메일 가져오기 API 오류:', error); alert('메일 가져오기 시작 중 오류 발생.'); })
            .finally(() => { 
                // 버튼은 페이지 새로고침 시 초기화되므로 복원 로직 제거
            });
        });
     }
    
    if (classifyBtn) { 
        classifyBtn.addEventListener('click', () => {
            classifyBtn.disabled = true; classifyBtn.innerHTML = `<span class="material-symbols-outlined">hourglass_top</span> 분류 중...`;
            fetch('/api/classify-emails', { method: 'POST' })
            .then(res => res.json()).then(data => {
                alert(data.message);
                if (data.status === 'success') {
                     // 분류가 끝나면 잠시 후 '전체 메일' 탭으로 전환하여 결과 확인 유도
                    setTimeout(() => switchView('all'), 5000); // 5초 후
                }
            }).catch(error => { console.error('분류 API 호출 오류:', error); alert('메일 분류 시작 중 오류 발생.'); })
            .finally(() => { classifyBtn.disabled = false; classifyBtn.innerHTML = `<span class="material-symbols-outlined">auto_awesome</span> 메일 분류`; });
        });
    }

    // 이메일 목록 클릭 시 상세 보기 모달 열기 (이벤트 위임 사용)
    emailList.addEventListener('click', (event) => {
        const emailItem = event.target.closest('.email-item');
        if (emailItem && event.target.type !== 'checkbox') {
            const mailNum = emailItem.dataset.emailId;
            if (mailNum) {
                openEmailDetailModal(mailNum);
            }
        }
    });

    // 모달 닫기 버튼 클릭 이벤트
    if(closeDetailModalBtn) { // 요소가 있는지 확인 후 이벤트 리스너 추가
        closeDetailModalBtn.addEventListener('click', closeEmailDetailModal);
    }

    // 모달 바깥 영역 클릭 시 닫기
    if(detailModal) { // 요소가 있는지 확인 후 이벤트 리스너 추가
        detailModal.addEventListener('click', (event) => {
            if (event.target === detailModal) {
                closeEmailDetailModal();
            }
        });
    }

    // --- 초기화 ---
    switchView('all'); // 페이지 로드 시 '전체 메일' 대시보드를 표시
});

