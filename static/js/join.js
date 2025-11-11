// 회원가입 폼의 유효성 검사나 서버 통신과 같은
// 동적인 기능을 추가할 수 있습니다.

document.addEventListener('DOMContentLoaded', () => {
    const form = document.querySelector('.join-form');
    
    form.addEventListener('submit', (event) => {
        event.preventDefault(); // 폼의 기본 제출 동작을 막습니다.

        // 각 입력 필드의 값을 가져옵니다.
        const lastName = document.getElementById('last-name').value;
        const firstName = document.getElementById('first-name').value;
        const companyName = document.getElementById('company-name').value;
        const userId = document.getElementById('user-id').value;
        const password = document.getElementById('password').value;

        // 간단한 유효성 검사
        if (!firstName || !userId || !password) {
            alert('필수 항목(이름, 아이디, 비밀번호)을 모두 입력해주세요.');
            return;
        }

        console.log('회원가입 정보:', {
            lastName,
            firstName,
            companyName,
            userId,
            password
        });
        
        // 여기에 실제 서버로 데이터를 보내는 로직을 추가할 수 있습니다.
        alert('회원가입 정보가 콘솔에 출력되었습니다. (서버 연동 필요)');
    });
});
