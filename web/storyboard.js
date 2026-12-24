const player = document.querySelector('#film');
document.querySelectorAll('.jump').forEach((button) => {
  button.addEventListener('click', () => {
    player.currentTime = Number(button.dataset.start);
    player.scrollIntoView({ block: 'center' });
    player.play().catch(() => player.focus());
  });
});
