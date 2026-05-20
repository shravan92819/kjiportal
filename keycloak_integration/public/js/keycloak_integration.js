document.addEventListener('DOMContentLoaded', () => {
    const onFrappeApplication = () => {
        if (window.frappe && window.frappe.app) {
            frappe.app.logout = function() {
                var me = this;
                me.logged_out = true;
                return frappe.call({
                    method: "keycloak_integration.utils.custom_logout",
                    callback: function(r) {
                        if (r.exc) return;
                        window.location.href = r.message.redirect_url;
                    }
                });
            };
            console.log("KJ: logout override installed");
        } else {
            setTimeout(onFrappeApplication, 100);
        }
    };
    onFrappeApplication();
});
