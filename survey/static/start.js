/*
 * Signs the participant in from the invitation link: /start#K7QF-9XM2-PT4H
 *
 * The browser never sends the part after the "#" to the server, so the code
 * stays out of every server log. This script reads the code, removes it from
 * the address bar, and submits it to /sign-in in a POST request.
 *
 * Without JavaScript the participant sees the sign-in form and types the code.
 */
(function () {
    var code = "";
    try {
        code = decodeURIComponent(window.location.hash.slice(1)).trim();
    } catch (error) {
        return; // The code isn't valid text. Leave the form for the participant to fill in.
    }
    if (!code) {
        return;
    }

    var input = document.getElementById("access-code");
    var form = input && input.form;
    if (!form) {
        return;
    }

    // Remove the code from the address bar and the browser history.
    window.history.replaceState(null, "", window.location.pathname);

    input.value = code;
    form.submit();
})();
