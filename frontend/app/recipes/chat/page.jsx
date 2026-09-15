import Layout from '../../components/Layout';
import Chat from '../../components/Chat';

export default function ChatPage() {
    return (
        <Layout>
            <div className="py-4 sm:py-6">
                <header className="max-w-5xl mx-auto px-4 sm:px-6 lg:px-8">
                    <h1 className="text-3xl font-bold leading-tight text-gray-900">
                        Chatbot
                    </h1>
                    <p className="mt-1 text-sm text-gray-500">
                        Get personalized recipe and nutrition suggestions.
                    </p>
                </header>
                <div className="max-w-5xl mx-auto px-4 sm:px-6 lg:px-8 mt-4">
                    <Chat />
                </div>
            </div>
        </Layout>
    );
}