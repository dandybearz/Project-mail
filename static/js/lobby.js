console.log("지메일 분류기 페이지가 로드되었습니다.");

document.addEventListener('DOMContentLoaded', () => {
    const mobileMenuButton = document.querySelector('.mobile-menu-button');
    const nav = document.querySelector('.main-nav');

    if (mobileMenuButton && nav) {
        mobileMenuButton.addEventListener('click', () => {
            alert('모바일 메뉴가 클릭되었습니다!');
        });
    }
});