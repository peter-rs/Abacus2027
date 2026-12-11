import { useEffect, useState } from "react";
import { Helmet } from "react-helmet";
import axios from "axios";

import DirectoryBreadcrumbs from '../components/DirectoryBreadcrumbs';
import MenuComponent from '../components/MenuComponent';

import '../../styling/AdminMenu.scss';
import '../../styling/TeacherTshirts.scss';

interface ShirtCounts {
    small: string;
    medium: string;
    large: string;
    xlarge: string;
}

const EMPTY_COUNTS: ShirtCounts = { small: '0', medium: '0', large: '0', xlarge: '0' };

export default function TeacherTshirts() {
    const [counts, setCounts] = useState<ShirtCounts>(EMPTY_COUNTS);
    const [schoolName, setSchoolName] = useState('');
    const [loading, setLoading] = useState(true);
    const [saving, setSaving] = useState(false);
    const [error, setError] = useState('');
    const [success, setSuccess] = useState('');

    const authHeaders = () => ({
        headers: { Authorization: `Bearer ${localStorage.getItem('AUTOTA_AUTH_TOKEN')}` },
    });

    useEffect(() => {
        const baseUrl = import.meta.env.VITE_API_URL as string | undefined;

        axios
            .get(`${baseUrl}/api/tshirts`, authHeaders())
            .then((res) => {
                const shirts = res.data?.tshirts || {};
                setCounts({
                    small: String(shirts.small ?? 0),
                    medium: String(shirts.medium ?? 0),
                    large: String(shirts.large ?? 0),
                    xlarge: String(shirts.xlarge ?? 0),
                });
                setSchoolName(res.data?.school_name || '');
            })
            .catch((err) => {
                setError(err.response?.data?.message || 'Could not load your current T-shirt counts.');
            })
            .finally(() => setLoading(false));
    }, []);

    const handleChange = (field: keyof ShirtCounts) => (ev: React.ChangeEvent<HTMLInputElement>) => {
        setCounts((prev) => ({ ...prev, [field]: ev.target.value }));
    };

    const handleSubmit = (ev: React.FormEvent<HTMLFormElement>) => {
        ev.preventDefault();
        setError('');
        setSuccess('');
        setSaving(true);

        const baseUrl = import.meta.env.VITE_API_URL as string | undefined;

        axios
            .put(
                `${baseUrl}/api/tshirts`,
                {
                    small: Number(counts.small),
                    medium: Number(counts.medium),
                    large: Number(counts.large),
                    xlarge: Number(counts.xlarge),
                },
                authHeaders(),
            )
            .then((res) => {
                const shirts = res.data?.tshirts || {};
                setCounts({
                    small: String(shirts.small ?? 0),
                    medium: String(shirts.medium ?? 0),
                    large: String(shirts.large ?? 0),
                    xlarge: String(shirts.xlarge ?? 0),
                });
                setSuccess('T-shirt counts saved.');
            })
            .catch((err) => {
                setError(err.response?.data?.message || 'Could not save your T-shirt counts.');
            })
            .finally(() => setSaving(false));
    };

    return (
        <>
            <Helmet>
                <title>[Teacher] School T-Shirts</title>
            </Helmet>

            <MenuComponent />

            <div className="admin-menu-root">
                <DirectoryBreadcrumbs
                    items={[
                        { label: 'Teacher Home', to: '/teacher/home' },
                        { label: 'School T-Shirts' },
                    ]}
                    trailingSeparator={true}
                />

                <div className="pageTitle">School T-Shirts</div>

                <div className="admin-menu-content">
                    {loading ? (
                        <div className="tshirts-loading">Loading your current counts…</div>
                    ) : (
                        <form className="tshirts-form" onSubmit={handleSubmit}>
                            {schoolName ? (
                                <div className="tshirts-form__school">{schoolName}</div>
                            ) : null}

                            <label className="tshirts-label" htmlFor="tshirts-small">Small</label>
                            <input
                                id="tshirts-small"
                                className="tshirts-input"
                                type="number"
                                min={0}
                                required
                                value={counts.small}
                                onChange={handleChange('small')}
                            />

                            <label className="tshirts-label" htmlFor="tshirts-medium">Medium</label>
                            <input
                                id="tshirts-medium"
                                className="tshirts-input"
                                type="number"
                                min={0}
                                required
                                value={counts.medium}
                                onChange={handleChange('medium')}
                            />

                            <label className="tshirts-label" htmlFor="tshirts-large">Large</label>
                            <input
                                id="tshirts-large"
                                className="tshirts-input"
                                type="number"
                                min={0}
                                required
                                value={counts.large}
                                onChange={handleChange('large')}
                            />

                            <label className="tshirts-label" htmlFor="tshirts-xlarge">X-Large</label>
                            <input
                                id="tshirts-xlarge"
                                className="tshirts-input"
                                type="number"
                                min={0}
                                required
                                value={counts.xlarge}
                                onChange={handleChange('xlarge')}
                            />

                            <button className="tshirts-submit" type="submit" disabled={saving}>
                                {saving ? 'Saving…' : 'Save'}
                            </button>

                            {error ? <div className="tshirts-message tshirts-message--error" role="alert">{error}</div> : null}
                            {success ? <div className="tshirts-message tshirts-message--ok">{success}</div> : null}
                        </form>
                    )}
                </div>
            </div>
        </>
    );
}
