document.addEventListener("click", (event) => {
    const trigger = event.target.closest("[data-confirm]");
    if (!trigger) {
        return;
    }

    const message = trigger.getAttribute("data-confirm");
    if (message && !window.confirm(message)) {
        event.preventDefault();
    }
});

window.addEventListener("load", () => {
    const flashes = document.querySelectorAll(".flash");
    if (!flashes.length) {
        return;
    }

    window.setTimeout(() => {
        flashes.forEach((flash) => {
            flash.style.opacity = "0";
            flash.style.transform = "translateY(-4px)";
            flash.style.transition = "opacity 0.2s ease, transform 0.2s ease";
        });
    }, 4500);
});
