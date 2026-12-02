import { useState } from "react";
import axios from "axios";
import { Helmet } from "react-helmet";

import DirectoryBreadcrumbs from '../components/DirectoryBreadcrumbs';
import MenuComponent from '../components/MenuComponent';

import '../../styling/AdminMenu.scss';
import '../../styling/AdminCreateCompetitionAdmin.scss';

const DIVISIONS = ['Blue', 'Gold', 'Eagle'];

export default function AdminCreateCompetitionAdmin() {
    const [fname, setFname] = useState('');
    const [lname, setLname] = useState('');
    const [email, setEmail] = useState('');
    const [divisions, setDivisions] = useState<string[]>([]);
    const [submitting, setSubmitting] = useState(false);
    const [error, setError] = useState('');
    const [success, setSuccess] = useState('');
    const [pendingInviteId, setPendingInviteId] = useState<number | null>(null);

    const toggleDivision = (name: string) => {
        setDivisions((prev) =>
            prev.includes(name) ? prev.filter((d) => d !== name) : [...prev, name]
        );
    };

    const authHeaders = () => ({
        headers: { Authorization: `Bearer ${localStorage.getItem('AUTOTA_AUTH_TOKEN')}` },
    });

    const errorText = (err: any, fallback: string) =>
        err.response?.status === 403
            ? 'You are not allowed to do that.'
            : err.response?.data?.message || fallback;

    // Sends (or re-sends) the password link for an account that already exists.
    const sendInvite = async (id: number) => {
        setError('');
        setSubmitting(true);
        try {
            const res = await axios.post(
                `${import.meta.env.VITE_API_URL}/auth/competition-admin/invite`,
                { id },
                authHeaders()
            );
            setSuccess(`Competition admin created. ${res.data?.message || 'Password link emailed.'}`);
            setPendingInviteId(null);
        } catch (err: any) {
            setSuccess('');
            setPendingInviteId(id);
            setError(`Account created, but the email failed: ${errorText(err, 'Could not send the password link.')}`);
        } finally {
            setSubmitting(false);
        }
    };

    const handleSubmit = async (ev: React.FormEvent) => {
        ev.preventDefault();
        setError('');
        setSuccess('');

        if (divisions.length === 0) {
            setError('Choose at least one division.');
            return;
        }

        setSubmitting(true);
        try {
            const res = await axios.post(
                `${import.meta.env.VITE_API_URL}/auth/competition-admin/create`,
                { fname, lname, email, divisions },
                authHeaders()
            );
            setFname('');
            setLname('');
            setEmail('');
            setDivisions([]);
            await sendInvite(res.data.id);
        } catch (err: any) {
            setError(errorText(err, 'Could not create competition admin.'));
            setSubmitting(false);
        }
    };

    return (
        <>
            <Helmet>
                <title>[Admin] Create Competition Admin</title>
            </Helmet>

            <MenuComponent />

            <div className="admin-menu-root">
                <DirectoryBreadcrumbs
                    items={[
                        { label: 'Admin Menu', to: '/admin' },
                        { label: 'Create Competition Admin' },
                    ]}
                    trailingSeparator={true}
                />

                <div className="pageTitle">Create Competition Admin</div>

                <div className="admin-menu-content">
                    <form className="cca-form" onSubmit={handleSubmit}>
                        <label className="cca-label" htmlFor="cca-fname">First name</label>
                        <input
                            id="cca-fname"
                            className="cca-input"
                            required
                            value={fname}
                            onChange={(e) => setFname(e.target.value)}
                        />

                        <label className="cca-label" htmlFor="cca-lname">Last name</label>
                        <input
                            id="cca-lname"
                            className="cca-input"
                            required
                            value={lname}
                            onChange={(e) => setLname(e.target.value)}
                        />

                        <label className="cca-label" htmlFor="cca-email">Email</label>
                        <input
                            id="cca-email"
                            className="cca-input"
                            type="email"
                            required
                            value={email}
                            onChange={(e) => setEmail(e.target.value)}
                        />

                        <fieldset className="cca-divisions">
                            <legend className="cca-label">Divisions</legend>
                            {DIVISIONS.map((name) => (
                                <label key={name} className="cca-check">
                                    <input
                                        type="checkbox"
                                        checked={divisions.includes(name)}
                                        onChange={() => toggleDivision(name)}
                                    />
                                    {name}
                                </label>
                            ))}
                        </fieldset>

                        <button className="cca-submit" type="submit" disabled={submitting}>
                            {submitting ? 'Creating…' : 'Create competition admin'}
                        </button>

                        {error ? <div className="cca-message cca-message--error" role="alert">{error}</div> : null}
                        {success ? <div className="cca-message cca-message--ok" role="status">{success}</div> : null}

                        {pendingInviteId !== null ? (
                            <button
                                className="cca-submit"
                                type="button"
                                disabled={submitting}
                                onClick={() => sendInvite(pendingInviteId)}
                            >
                                Resend password link
                            </button>
                        ) : null}
                    </form>
                </div>
            </div>
        </>
    );
}